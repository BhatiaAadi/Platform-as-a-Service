from __future__ import annotations

import asyncio
import os
import signal

from inboxpilot.agents.classify_agent import ClassifyAgent
from inboxpilot.agents.fetch_agent import FetchAgent
from inboxpilot.agents.respond_agent import RespondAgent
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import AgentRequest, AgentResponse
from inboxpilot.config_loader import load_config
from a2a.kafka_rpc import KafkaRPC


logger = get_logger("services.agent")

def _build_agent(kind: str):
    if kind == "classify":
        return ClassifyAgent()
    if kind == "fetch":
        return FetchAgent()
    if kind == "respond":
        return RespondAgent()
    raise ValueError(f"Unknown agent kind: {kind}")


async def amain() -> None:
    agent_kind = os.getenv("AGENT_KIND")
    if not agent_kind:
        raise RuntimeError("AGENT_KIND is required")

    config = load_config()
    kafka_servers = config.get("kafka", {}).get("bootstrap_servers", "kafka:9092")

    agent = _build_agent(agent_kind)
    logger.info("Agent service initialized kind=%s", agent_kind)

    rpc = KafkaRPC(
        bootstrap_servers=kafka_servers,
        response_topic="tool.results",
        group_id=f"agent_group_{agent_kind}"
    )
    await rpc.start()
    agent.set_rpc(rpc)

    async def handler(data: dict) -> dict:
        request = AgentRequest.model_validate(data)
        logger.info("Agent run start kind=%s trace_id=%s", agent_kind, request.trace_id)
        response = await agent.run(request)
        logger.info("Agent run success kind=%s trace_id=%s", agent_kind, request.trace_id)
        return response.model_dump()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    listen_task = asyncio.create_task(
        rpc.listen("agent.commands", "agent.responses", agent_kind, handler)
    )
    
    await stop_event.wait()
    logger.info("Shutting down agent service %s", agent_kind)
    listen_task.cancel()
    await rpc.stop()


def main():
    asyncio.run(amain())


if __name__ == "__main__":
    main()
