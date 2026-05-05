from __future__ import annotations

import asyncio
import signal

from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import ToolRequest, ToolResponse
from inboxpilot.platform_kafka import KafkaInterfaceWorker, load_kafka_interface_config
from inboxpilot.tools.draft_tool import DraftTool


tool = DraftTool()
logger = get_logger("services.draft")
config = load_config()


def _handle_tool(payload: dict[str, object]) -> dict[str, object]:
    request = ToolRequest.model_validate(payload)
    logger.info("Tool run start tool=draft trace_id=%s", request.trace_id)
    result = tool.run(request.payload)
    logger.info("Tool run success tool=draft trace_id=%s", request.trace_id)
    return ToolResponse(trace_id=request.trace_id, tool="draft", result=result).model_dump()


worker = KafkaInterfaceWorker(
    settings=load_kafka_interface_config(config),
    target_kind="tool",
    target_name="draft",
    handler=lambda _trace_id, payload: _handle_tool(payload),
)


async def _serve() -> None:
    await worker.start()
    logger.info("Draft kafka worker started")
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    try:
        loop.add_signal_handler(signal.SIGINT, stop_event.set)
        loop.add_signal_handler(signal.SIGTERM, stop_event.set)
    except NotImplementedError:
        pass
    try:
        await stop_event.wait()
    finally:
        await worker.stop()
        logger.info("Draft kafka worker stopped")

def main() -> None:
    logger.info("Starting draft kafka worker")
    asyncio.run(_serve())


if __name__ == "__main__":
    main()
