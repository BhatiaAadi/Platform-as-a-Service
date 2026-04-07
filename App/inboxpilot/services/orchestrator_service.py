from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from a2a.kafka_bus import KafkaBus
from a2a.kafka_rpc import KafkaRPC
from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import EmailInput, OrchestratorResponse
from inboxpilot.orchestrator import Orchestrator


config = load_config()
logger = get_logger("services.orchestrator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    kafka_config = config.get("kafka")
    max_retries = int(os.getenv("KAFKA_STARTUP_RETRIES", "30"))
    retry_delay = float(os.getenv("KAFKA_RETRY_DELAY_SECONDS", "2.0"))
    bus = KafkaBus(
        bootstrap_servers=kafka_config["bootstrap_servers"],
        topic=kafka_config["trace_topic"],
        max_retries=max_retries,
        retry_delay_seconds=retry_delay,
    )
    rpc = KafkaRPC(
        bootstrap_servers=kafka_config["bootstrap_servers"],
        response_topic="agent.responses",
        group_id="orchestrator_service"
    )
    logger.info("Starting orchestrator bus bootstrap=%s topic=%s", kafka_config["bootstrap_servers"], kafka_config["trace_topic"])
    await bus.start()
    await rpc.start()
    app.state.orchestrator = Orchestrator(rpc=rpc, bus=bus)
    logger.info("Orchestrator startup complete")
    try:
        yield
    finally:
        logger.info("Stopping orchestrator logic/bus")
        await rpc.stop()
        await bus.stop()


app = FastAPI(title="InboxPilot Orchestrator", lifespan=lifespan)


@app.get("/")
async def index() -> FileResponse:
    web_root = Path(__file__).resolve().parents[2] / "web" / "index.html"
    return FileResponse(web_root)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "orchestrator"}


@app.post("/orchestrate", response_model=OrchestratorResponse)
async def orchestrate(payload: EmailInput) -> OrchestratorResponse:
    try:
        orchestrator = app.state.orchestrator
        logger.info("Orchestrate start sender=%s subject=%s", payload.sender, payload.subject)
        response = await orchestrator.run(payload)
        logger.info("Orchestrate success trace_id=%s", response.trace_id)
        return response
    except Exception as exc:
        logger.exception("Orchestrate failed sender=%s subject=%s", payload.sender, payload.subject)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting orchestrator service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
