from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from kafka.bus import KafkaBus
from kafka.registry import ServiceRegistry
from kafka.rpc import KafkaRPC, init_rpc
from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import attach_kafka_handler, get_logger
from inboxpilot.models import ToolRequest, ToolResponse
from inboxpilot.tools.calendar_tool import CalendarTool


tool = CalendarTool()
logger = get_logger("services.calendar")
config = load_config()


@asynccontextmanager
async def lifespan(app: FastAPI):
    kafka_cfg = config.get("kafka", {})
    bootstrap = kafka_cfg.get("bootstrap_servers", "kafka:9092")

    bus = KafkaBus(bootstrap_servers=bootstrap)
    await bus.start()

    log_handler = attach_kafka_handler(bootstrap, service_name="calendar")

    registry = ServiceRegistry(bus, "calendar")
    await registry.register()

    rpc = KafkaRPC(bus, service_name="calendar")
    await rpc.start()
    init_rpc(rpc)

    async def kafka_handler(payload: dict[str, Any]) -> dict[str, Any]:
        request = ToolRequest(**payload)
        logger.info("Tool run start tool=calendar trace_id=%s", request.trace_id)
        result = tool.run(request.payload)
        logger.info("Tool run success tool=calendar trace_id=%s", request.trace_id)
        return ToolResponse(
            trace_id=request.trace_id, tool="calendar", result=result
        ).model_dump()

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


app = FastAPI(title="InboxPilot Tool: calendar", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "tool": "calendar"}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting calendar service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
