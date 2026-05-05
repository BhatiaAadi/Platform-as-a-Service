from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import EmailInput, OrchestratorResponse
from inboxpilot.orchestrator import Orchestrator
from inboxpilot.platform_kafka import KafkaInterfaceClient, load_kafka_interface_config


config = load_config()
logger = get_logger("services.orchestrator")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_kafka_interface_config(config)
    platform_client = KafkaInterfaceClient(settings=settings)
    logger.info(
        "Starting orchestrator kafka client bootstrap=%s",
        settings.bootstrap_servers,
    )
    await platform_client.start()
    app.state.orchestrator = Orchestrator(platform_client=platform_client)
    app.state.platform_client = platform_client
    logger.info("Orchestrator startup complete")
    try:
        yield
    finally:
        logger.info("Stopping orchestrator kafka client")
        await app.state.platform_client.stop()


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
