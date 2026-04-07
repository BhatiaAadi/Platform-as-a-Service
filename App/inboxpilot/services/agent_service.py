from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from kafka.bus import KafkaBus
from kafka.registry import ServiceRegistry
from kafka.rpc import KafkaRPC, init_rpc
from inboxpilot.agents.classify_agent import ClassifyAgent
from inboxpilot.agents.fetch_agent import FetchAgent
from inboxpilot.agents.respond_agent import RespondAgent
from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import attach_kafka_handler, get_logger
from inboxpilot.models import AgentRequest, AgentResponse


logger = get_logger("services.agent")
config = load_config()


def _kafka_bootstrap() -> str:
    kafka_cfg = config.get("kafka")
    if not kafka_cfg:
        raise RuntimeError("config.yaml is missing the 'kafka' section")
    return kafka_cfg["bootstrap_servers"]


def _build_agent(kind: str):
    if kind == "classify":
        return ClassifyAgent()
    if kind == "fetch":
        return FetchAgent()
    if kind == "respond":
        return RespondAgent()
    raise ValueError(f"Unknown agent kind: {kind!r}")


async def _fetch_groq_key(rpc: KafkaRPC) -> None:
    """Request the Groq API key from the get_groq_api Kafka service.

    Only runs if GROQ_API_KEY is not already in the environment.
    """
    if os.getenv("GROQ_API_KEY"):
        return
    logger.info("Fetching GROQ_API_KEY via Kafka from get_groq_api service")
    result = await rpc.call("get_groq_api", {})
    api_key = result.get("api_key") or result.get("key")
    if not api_key:
        raise RuntimeError("get_groq_api Kafka service did not return an api_key")
    os.environ["GROQ_API_KEY"] = str(api_key)
    logger.info("GROQ_API_KEY set from get_groq_api Kafka service")


agent_kind = os.getenv("AGENT_KIND")
if not agent_kind:
    raise RuntimeError("AGENT_KIND environment variable is required")


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap = _kafka_bootstrap()
    bus = KafkaBus(bootstrap_servers=bootstrap)
    await bus.start()

    log_handler = attach_kafka_handler(bootstrap, service_name=agent_kind)

    registry = ServiceRegistry(bus, agent_kind)
    await registry.register()

    rpc = KafkaRPC(bus, service_name=agent_kind)
    await rpc.start()
    init_rpc(rpc)

    # Ensure GROQ_API_KEY is available before constructing agents
    await _fetch_groq_key(rpc)

    agent = _build_agent(agent_kind)
    logger.info("Agent service initialised kind=%s", agent_kind)

    async def kafka_handler(payload: dict[str, Any]) -> dict[str, Any]:
        request = AgentRequest(**payload)
        logger.info("Agent run start kind=%s trace_id=%s", agent_kind, request.trace_id)
        response: AgentResponse = await agent.run(request)
        logger.info("Agent run success kind=%s trace_id=%s", agent_kind, request.trace_id)
        return response.model_dump()

    serve_task = asyncio.create_task(rpc.serve(kafka_handler))

    try:
        yield
    finally:
        serve_task.cancel()
        try:
            await serve_task
        except asyncio.CancelledError:
            pass
        await rpc.stop()
        await log_handler.stop()
        await bus.stop()


app = FastAPI(title=f"InboxPilot Agent: {agent_kind}", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "agent": agent_kind}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting agent service kind=%s port=%s", agent_kind, port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
