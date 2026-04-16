from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import ToolRequest, ToolResponse
from inboxpilot.platform_kafka import KafkaInterfaceWorker, load_kafka_interface_config
from inboxpilot.tools.calendar_tool import CalendarTool


tool = CalendarTool()
logger = get_logger("services.calendar")
config = load_config()


def _handle_tool(payload: dict[str, object]) -> dict[str, object]:
    request = ToolRequest.model_validate(payload)
    logger.info("Tool run start tool=calendar trace_id=%s", request.trace_id)
    result = tool.run(request.payload)
    logger.info("Tool run success tool=calendar trace_id=%s", request.trace_id)
    return ToolResponse(trace_id=request.trace_id, tool="calendar", result=result).model_dump()


worker = KafkaInterfaceWorker(
    settings=load_kafka_interface_config(config),
    target_kind="tool",
    target_name="calendar",
    handler=lambda _trace_id, payload: _handle_tool(payload),
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await worker.start()
    logger.info("Calendar kafka worker started")
    try:
        yield
    finally:
        await worker.stop()
        logger.info("Calendar kafka worker stopped")


app = FastAPI(title="InboxPilot Tool: calendar", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "tool": "calendar", "transport": "kafka"}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting calendar service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
