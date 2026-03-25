from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException

from a2a.kafka_bus import KafkaBus
from inboxpilot.config_loader import load_config
from inboxpilot.models import EmailInput, OrchestratorResponse
from inboxpilot.orchestrator import Orchestrator


config = load_config()


@asynccontextmanager
async def lifespan(app: FastAPI):
    kafka_config = config.get("kafka")
    bus = KafkaBus(
        bootstrap_servers=kafka_config["bootstrap_servers"],
        topic=kafka_config["trace_topic"],
    )
    await bus.start()
    app.state.orchestrator = Orchestrator(bus=bus)
    try:
        yield
    finally:
        await bus.stop()


app = FastAPI(title="InboxPilot Orchestrator", lifespan=lifespan)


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
