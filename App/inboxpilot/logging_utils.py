from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kafka.log_handler import KafkaLogHandler


def get_logger(name: str) -> logging.Logger:
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    logger = logging.getLogger(name)
    logger.setLevel(level)
    return logger


def attach_kafka_handler(
    bootstrap_servers: str,
    service_name: str | None = None,
    level: int = logging.INFO,
) -> "KafkaLogHandler":
    """Attach a KafkaLogHandler to the root logger and start its drain task.

    Must be called from inside a running asyncio event loop (e.g. a FastAPI
    lifespan).  Returns the handler so the caller can await handler.stop()
    during shutdown.
    """
    from kafka.log_handler import KafkaLogHandler  # avoid circular import

    handler = KafkaLogHandler(
        bootstrap_servers=bootstrap_servers,
        service_name=service_name,
        level=level,
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
    handler.start()
    logging.getLogger().addHandler(handler)
    return handler
