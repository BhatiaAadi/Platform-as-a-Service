"""Low-level Kafka producer/consumer management.

KafkaBus owns the single AIOKafkaProducer shared across the whole service
process.  It provides:
  - start() / stop() with configurable retry-on-connect semantics
  - publish(topic, envelope) — serialise and send a KafkaEnvelope
  - subscribe(topic, group_id) — open and return an AIOKafkaConsumer
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

from kafka.protocol import KafkaEnvelope


class KafkaBus:
    """Wraps a Kafka producer and factory-creates consumers on demand."""

    def __init__(
        self,
        bootstrap_servers: str,
        max_retries: int = 30,
        retry_delay: float = 2.0,
    ) -> None:
        self._bootstrap_servers = bootstrap_servers
        self._max_retries = max_retries
        self._retry_delay = retry_delay
        self._producer: AIOKafkaProducer | None = None

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Connect to Kafka, retrying up to *max_retries* times."""
        last_error: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            producer = AIOKafkaProducer(bootstrap_servers=self._bootstrap_servers)
            try:
                await producer.start()
                self._producer = producer
                return
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                await producer.stop()
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_delay)

        raise RuntimeError(
            f"Cannot connect to Kafka at {self._bootstrap_servers!r} "
            f"after {self._max_retries} attempts"
        ) from last_error

    async def stop(self) -> None:
        """Disconnect from Kafka."""
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None

    # ── Publish ────────────────────────────────────────────────────────────────

    async def publish(self, topic: str, envelope: KafkaEnvelope) -> None:
        """Serialise *envelope* to JSON and send it to *topic*."""
        if self._producer is None:
            raise RuntimeError("KafkaBus is not started")
        await self._producer.send_and_wait(
            topic, envelope.model_dump_json().encode("utf-8")
        )

    # ── Subscribe ──────────────────────────────────────────────────────────────

    async def subscribe(
        self,
        topic: str,
        group_id: str,
        auto_offset_reset: str = "latest",
    ) -> AIOKafkaConsumer:
        """Open and start a new consumer for *topic* in *group_id*.

        The caller owns the returned consumer and is responsible for calling
        ``consumer.stop()`` when finished.
        """
        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=self._bootstrap_servers,
            group_id=group_id,
            auto_offset_reset=auto_offset_reset,
            enable_auto_commit=True,
        )
        await consumer.start()
        return consumer

    # ── Convenience deserialiser ───────────────────────────────────────────────

    @staticmethod
    def decode(raw: bytes) -> dict[str, Any]:
        """Decode raw Kafka message bytes into a plain dict."""
        return json.loads(raw)
