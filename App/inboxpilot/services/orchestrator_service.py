from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from kafka.bus import KafkaBus
from kafka.registry import ServiceRegistry
from kafka.rpc import KafkaRPC, init_rpc
from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import attach_kafka_handler, get_logger
from inboxpilot.models import EmailInput, OrchestratorResponse
from inboxpilot.orchestrator import Orchestrator


config = load_config()
logger = get_logger("services.orchestrator")


def _kafka_config() -> dict:
    kafka_cfg = config.get("kafka")
    if not kafka_cfg:
        raise RuntimeError("config.yaml is missing the 'kafka' section")
    return kafka_cfg


@asynccontextmanager
async def lifespan(app: FastAPI):
    kafka_cfg = _kafka_config()
    bootstrap = kafka_cfg["bootstrap_servers"]
    max_retries = int(os.getenv("KAFKA_STARTUP_RETRIES", "30"))
    retry_delay = float(os.getenv("KAFKA_RETRY_DELAY_SECONDS", "2.0"))

    bus = KafkaBus(
        bootstrap_servers=bootstrap,
        max_retries=max_retries,
        retry_delay=retry_delay,
    )
    logger.info("Connecting to Kafka bootstrap=%s", bootstrap)
    await bus.start()
    logger.info("Kafka connected")

    # Attach Kafka log handler so all logs stream to inboxpilot.logs
    log_handler = attach_kafka_handler(bootstrap, service_name="orchestrator")

    # Register this service in the Kafka registry
    registry = ServiceRegistry(bus, "orchestrator")
    await registry.register()

    # Start the RPC layer (reply consumer + dispatch loop)
    rpc = KafkaRPC(bus, service_name="orchestrator")
    await rpc.start()
    init_rpc(rpc)

    app.state.orchestrator = Orchestrator(bus=bus)
    logger.info("Orchestrator startup complete")

    try:
        yield
    finally:
        logger.info("Orchestrator shutting down")
        await rpc.stop()
        await log_handler.stop()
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
        logger.exception(
            "Orchestrate failed sender=%s subject=%s", payload.sender, payload.subject
        )
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting orchestrator service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
