from __future__ import annotations

import asyncio
import json
from typing import Any

from aiokafka import AIOKafkaProducer


class KafkaBus:
    def __init__(
        self,
        bootstrap_servers: str,
        topic: str,
        max_retries: int = 30,
        retry_delay_seconds: float = 2.0,
    ) -> None:
        self._bootstrap_servers = bootstrap_servers
        self._topic = topic
        self._max_retries = max_retries
        self._retry_delay_seconds = retry_delay_seconds
        self._producer: AIOKafkaProducer | None = None

    async def start(self) -> None:
        if self._producer is not None:
            return

        last_error: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            producer = AIOKafkaProducer(bootstrap_servers=self._bootstrap_servers)
            try:
                await producer.start()
                self._producer = producer
                return
            except Exception as exc:
                last_error = exc
                await producer.stop()
                if attempt == self._max_retries:
                    break
                await asyncio.sleep(self._retry_delay_seconds)

        raise RuntimeError(
            f"Unable to connect to Kafka after {self._max_retries} attempts "
            f"at {self._bootstrap_servers}"
        ) from last_error

    async def stop(self) -> None:
        if self._producer is None:
            return
        await self._producer.stop()
        self._producer = None

    async def send_event(self, event: dict[str, Any]) -> None:
        if self._producer is None:
            raise RuntimeError("Kafka producer is not started")
        payload = json.dumps(event).encode("utf-8")
        await self._producer.send_and_wait(self._topic, payload)
