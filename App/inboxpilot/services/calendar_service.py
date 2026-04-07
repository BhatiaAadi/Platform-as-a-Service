from __future__ import annotations

import asyncio
import os
import signal

from inboxpilot.logging_utils import get_logger
from inboxpilot.models import ToolRequest, ToolResponse
from inboxpilot.tools.calendar_tool import CalendarTool
from inboxpilot.config_loader import load_config
from a2a.kafka_rpc import KafkaRPC

tool = CalendarTool()
logger = get_logger("services.calendar")


async def amain() -> None:
    config = load_config()
    kafka_servers = config.get("kafka", {}).get("bootstrap_servers", "kafka:9092")

    rpc = KafkaRPC(
        bootstrap_servers=kafka_servers,
        group_id="tool_group_calendar"
    )
    await rpc.start()

    async def handler(data: dict) -> dict:
        request = ToolRequest.model_validate(data)
        logger.info("Tool run start tool=calendar trace_id=%s", request.trace_id)
        result = tool.run(request.payload)
        logger.info("Tool run success tool=calendar trace_id=%s", request.trace_id)
        return {"tool": "calendar", "result": result}

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    listen_task = asyncio.create_task(
        rpc.listen("tool.requests", "tool.results", "calendar", handler)
    )
    
    await stop_event.wait()
    logger.info("Shutting down calendar service")
    listen_task.cancel()
    await rpc.stop()


def main():
    asyncio.run(amain())


if __name__ == "__main__":
    main()
