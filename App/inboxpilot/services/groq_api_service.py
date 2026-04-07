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


logger = get_logger("services.get_groq_api")
config = load_config()


def _get_api_key() -> str:
    """Return the Groq API key from the environment."""
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set in this service's environment")
    return key


@asynccontextmanager
async def lifespan(app: FastAPI):
    kafka_cfg = config.get("kafka", {})
    bootstrap = kafka_cfg.get("bootstrap_servers", "kafka:9092")

    bus = KafkaBus(bootstrap_servers=bootstrap)
    await bus.start()

    log_handler = attach_kafka_handler(bootstrap, service_name="get_groq_api")

    registry = ServiceRegistry(bus, "get_groq_api")
    await registry.register()

    rpc = KafkaRPC(bus, service_name="get_groq_api")
    await rpc.start()
    init_rpc(rpc)

    async def kafka_handler(payload: dict[str, Any]) -> dict[str, Any]:  # noqa: ARG001
        logger.info("Secret service Kafka request received")
        return {"api_key": _get_api_key()}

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


app = FastAPI(title="InboxPilot Secret Service: get-groq-api", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "get-groq-api"}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting get-groq-api service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
