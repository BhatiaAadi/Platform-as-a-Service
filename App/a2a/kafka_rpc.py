from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Awaitable

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

logger = logging.getLogger("a2a.kafka_rpc")

class KafkaRPC:
    def __init__(self, bootstrap_servers: str, response_topic: str | None = None, group_id: str = "default_rpc") -> None:
        self.bootstrap_servers = bootstrap_servers
        self.response_topic = response_topic
        self.group_id = group_id
        self._producer: AIOKafkaProducer | None = None
        self._consumer: AIOKafkaConsumer | None = None
        self._futures: dict[str, asyncio.Future] = {}
        self._listen_task: asyncio.Task | None = None

    async def start(self, max_retries: int = 30, retry_delay: float = 2.0) -> None:
        from aiokafka.errors import KafkaConnectionError
        for attempt in range(1, max_retries + 1):
            try:
                if not self._producer:
                    self._producer = AIOKafkaProducer(bootstrap_servers=self.bootstrap_servers)
                    await self._producer.start()
                
                if self.response_topic and not self._consumer:
                    self._consumer = AIOKafkaConsumer(
                        self.response_topic,
                        bootstrap_servers=self.bootstrap_servers,
                        group_id=self.group_id + "_responses",
                    )
                    await self._consumer.start()
                    self._listen_task = asyncio.create_task(self._response_loop())
                    await asyncio.sleep(0.1)
                return
            except KafkaConnectionError as e:
                if attempt == max_retries:
                    logger.error("Failed to connect to Kafka after %d attempts", max_retries)
                    raise
                logger.warning("Kafka connect failed, retrying %d/%d...", attempt, max_retries)
                await asyncio.sleep(retry_delay)

    async def stop(self) -> None:
        if self._listen_task:
            self._listen_task.cancel()
        if self._consumer:
            await self._consumer.stop()
        if self._producer:
            await self._producer.stop()

    async def call(self, target_topic: str, target: str, payload: dict[str, Any], timeout: float = 30.0) -> dict[str, Any]:
        """Send a message to target_topic and wait for the response on self.response_topic."""
        if not self._producer:
            await self.start()
        if not self.response_topic:
            raise RuntimeError("Cannot call() without setting response_topic during init")

        trace_id = payload.get("trace_id")
        if not trace_id:
            raise ValueError("Payload must contain trace_id")

        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self._futures[trace_id] = future

        msg = {
            "trace_id": trace_id,
            "target": target,
            **payload
        }
        logger.info("KafkaRPC CALL -> %s (target=%s) trace_id=%s", target_topic, target, trace_id)
        await self._producer.send_and_wait(target_topic, json.dumps(msg).encode("utf-8"))

        try:
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            self._futures.pop(trace_id, None)
            raise TimeoutError(f"KafkaRPC call timed out waiting for trace_id={trace_id}")

    async def _response_loop(self) -> None:
        try:
            async for msg in self._consumer:
                data = json.loads(msg.value.decode("utf-8"))
                trace_id = data.get("trace_id")
                if trace_id in self._futures:
                    logger.info("KafkaRPC RESOLVE <- trace_id=%s", trace_id)
                    if not self._futures[trace_id].done():
                        self._futures[trace_id].set_result(data)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.exception("KafkaRPC response loop failed: %s", e)

    async def listen(self, listen_topic: str, response_topic: str, target_name: str, handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]], max_retries: int = 30, retry_delay: float = 2.0) -> None:
        """Indefinitely listen on listen_topic, run handler, publish to response_topic."""
        if not self._producer:
            await self.start(max_retries, retry_delay)

        from aiokafka.errors import KafkaConnectionError

        consumer = AIOKafkaConsumer(
            listen_topic,
            bootstrap_servers=self.bootstrap_servers,
            group_id=self.group_id + f"_{target_name}",
            # Use 'earliest' to ensure we process prior commands if we restart
            auto_offset_reset="earliest"
        )
        
        for attempt in range(1, max_retries + 1):
            try:
                await consumer.start()
                break
            except KafkaConnectionError:
                if attempt == max_retries:
                    raise
                logger.warning("Kafka listen connect failed, retrying %d/%d...", attempt, max_retries)
                await asyncio.sleep(retry_delay)
                
        logger.info("KafkaRPC LISTEN on %s (target=%s)", listen_topic, target_name)
        try:
            async for msg in consumer:
                data = json.loads(msg.value.decode("utf-8"))
                
                # Check target (optional routing)
                if data.get("target") and data.get("target") != target_name:
                    continue

                trace_id = data.get("trace_id")
                logger.info("KafkaRPC HANDLE <- %s (trace_id=%s)", listen_topic, trace_id)
                try:
                    result = await handler(data)
                    response_msg = {
                        "trace_id": trace_id,
                        **result  # Include status/outputs from handler
                    }
                except Exception as e:
                    logger.exception("KafkaRPC handler failed for trace=%s", trace_id)
                    response_msg = {
                        "trace_id": trace_id,
                        "status": "error",
                        "detail": str(e)
                    }

                logger.info("KafkaRPC ANSWER -> %s (trace_id=%s)", response_topic, trace_id)
                await self._producer.send_and_wait(response_topic, json.dumps(response_msg).encode("utf-8"))
        except asyncio.CancelledError:
            pass
        finally:
            await consumer.stop()
