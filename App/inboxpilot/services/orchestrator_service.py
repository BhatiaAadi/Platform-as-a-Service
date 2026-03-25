from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from a2a.kafka_bus import KafkaBus
from inboxpilot.config_loader import load_config
from inboxpilot.models import EmailInput, OrchestratorResponse
from inboxpilot.orchestrator import Orchestrator


config = load_config()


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
    await bus.start()
    app.state.orchestrator = Orchestrator(bus=bus)
    try:
        yield
    finally:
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
        return await orchestrator.run(payload)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
