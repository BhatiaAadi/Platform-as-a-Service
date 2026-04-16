from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from inboxpilot.agents.classify_agent import ClassifyAgent
from inboxpilot.agents.fetch_agent import FetchAgent
from inboxpilot.agents.respond_agent import RespondAgent
from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import AgentRequest
from inboxpilot.platform_kafka import KafkaInterfaceWorker, load_kafka_interface_config


logger = get_logger("services.agent")


def _build_agent(kind: str):
    if kind == "classify":
        return ClassifyAgent()
    if kind == "fetch":
        return FetchAgent()
    if kind == "respond":
        return RespondAgent()
    raise ValueError(f"Unknown agent kind: {kind}")


agent_kind = os.getenv("AGENT_KIND")
if not agent_kind:
    raise RuntimeError("AGENT_KIND is required")

agent = _build_agent(agent_kind)
logger.info("Agent service initialized kind=%s", agent_kind)
config = load_config()
worker = KafkaInterfaceWorker(
    settings=load_kafka_interface_config(config),
    target_kind="agent",
    target_name=agent_kind,
    handler=lambda _trace_id, payload: _handle_agent(payload),
)


async def _handle_agent(payload: dict[str, object]) -> dict[str, object]:
    request = AgentRequest.model_validate(payload)
    logger.info("Agent run start kind=%s trace_id=%s", agent_kind, request.trace_id)
    response = await agent.run(request)
    logger.info("Agent run success kind=%s trace_id=%s", agent_kind, request.trace_id)
    return response.model_dump()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await agent.start()
    await worker.start()
    logger.info("Agent kafka worker started kind=%s", agent_kind)
    try:
        yield
    finally:
        await worker.stop()
        await agent.stop()
        logger.info("Agent kafka worker stopped kind=%s", agent_kind)


app = FastAPI(title=f"InboxPilot Agent: {agent_kind}", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "agent": agent_kind, "transport": "kafka"}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting agent service kind=%s port=%s", agent_kind, port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
