"""Async-safe Python logging handler that streams records to Kafka.

Usage (inside a FastAPI lifespan):
    from inboxpilot.logging_utils import attach_kafka_handler
    handler = attach_kafka_handler(bootstrap_servers, service_name="orchestrator")
    ...
    await handler.stop()

Records are queued in memory and drained by a background asyncio task so the
handler never blocks the calling coroutine.  If the in-memory queue fills up
the record is silently dropped to avoid back-pressure on the application.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from kafka.protocol import TOPIC_LOGS, KafkaEnvelope


class KafkaLogHandler(logging.Handler):
    """Logging handler that forwards records to ``inboxpilot.logs``."""

    _MAX_QUEUE = 1_000

    def __init__(
        self,
        bootstrap_servers: str,
        service_name: str | None = None,
        level: int = logging.INFO,
    ) -> None:
        super().__init__(level=level)
        self._bootstrap_servers = bootstrap_servers
        self._service_name = service_name or os.getenv("SERVICE_NAME", "unknown")
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(
            maxsize=self._MAX_QUEUE
        )
        self._drain_task: asyncio.Task[None] | None = None

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    def start(self) -> None:
        """Schedule the drain task on the running event loop.

        Must be called from inside an async context (e.g. FastAPI lifespan).
        """
        self._drain_task = asyncio.create_task(self._drain())

    async def stop(self) -> None:
        """Flush remaining records and shut down."""
        if self._drain_task is not None:
            self._drain_task.cancel()
            try:
                await self._drain_task
            except asyncio.CancelledError:
                pass
            self._drain_task = None

    # ── logging.Handler interface ──────────────────────────────────────────────

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry: dict[str, Any] = {
                "level": record.levelname,
                "logger": record.name,
                "message": self.format(record),
                "timestamp": datetime.fromtimestamp(
                    record.created, tz=timezone.utc
                ).isoformat(),
                "service": self._service_name,
            }
            self._queue.put_nowait(entry)
        except asyncio.QueueFull:
            pass  # best-effort; never raise inside the logging machinery
        except Exception:  # noqa: BLE001
            self.handleError(record)

    # ── Internal ───────────────────────────────────────────────────────────────

    async def _drain(self) -> None:
        from aiokafka import AIOKafkaProducer  # local import avoids circular dep

        producer = AIOKafkaProducer(bootstrap_servers=self._bootstrap_servers)
        await producer.start()
        try:
            while True:
                entry = await self._queue.get()
                try:
                    envelope = KafkaEnvelope(
                        msg_type="log",
                        source=self._service_name,
                        payload=entry,
                    )
                    await producer.send_and_wait(
                        TOPIC_LOGS,
                        envelope.model_dump_json().encode("utf-8"),
                    )
                except Exception:  # noqa: BLE001
                    pass
        except asyncio.CancelledError:
            # Best-effort flush before shutdown
            while not self._queue.empty():
                try:
                    entry = self._queue.get_nowait()
                    envelope = KafkaEnvelope(
                        msg_type="log",
                        source=self._service_name,
                        payload=entry,
                    )
                    await producer.send_and_wait(
                        TOPIC_LOGS,
                        envelope.model_dump_json().encode("utf-8"),
                    )
                except Exception:  # noqa: BLE001
                    break
        finally:
            await producer.stop()
