"""Kafka-based request/response (RPC) using the correlation-ID pattern.

Public API
----------
  init_rpc(rpc)               — register the process-level KafkaRPC singleton
  call_agent(name, payload)   — send a request to an agent, await its reply
  call_tool(name, payload)    — send a request to a tool, await its reply

Both call_agent and call_tool are thin wrappers: all routing is Kafka-topic
based (inboxpilot.requests.<name>), so agents and tools are addressed by
name only — no URLs, no IP addresses, no ports.

KafkaRPC
--------
Instantiated once per service process.  It needs both a reply consumer (to
receive responses to outgoing requests) and exposes serve() to start
consuming incoming requests for this service and sending replies.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Awaitable, Callable

from aiokafka import AIOKafkaConsumer

from kafka.bus import KafkaBus
from kafka.protocol import (
    TOPIC_REPLIES,
    TOPIC_REQUESTS,
    KafkaEnvelope,
)

# ── Module-level singleton ─────────────────────────────────────────────────────

_rpc: KafkaRPC | None = None


def init_rpc(rpc: KafkaRPC) -> None:
    """Register the process-level KafkaRPC so call_agent/call_tool can use it."""
    global _rpc
    _rpc = rpc


async def call_agent(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Route a request to the named agent through Kafka and await its reply."""
    if _rpc is None:
        raise RuntimeError("KafkaRPC not initialised; call init_rpc() first")
    return await _rpc.call(name, payload)


async def call_tool(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Route a request to the named tool through Kafka and await its reply."""
    if _rpc is None:
        raise RuntimeError("KafkaRPC not initialised; call init_rpc() first")
    return await _rpc.call(name, payload)


# ── KafkaRPC ──────────────────────────────────────────────────────────────────


class KafkaRPC:
    """Kafka request/response built on top of KafkaBus.

    Protocol
    --------
    Request  → published to ``inboxpilot.requests.<destination>``
               payload: {correlation_id, payload}  (full KafkaEnvelope)
    Reply    → published to ``inboxpilot.replies``
               payload contains either {"result": ...} or {"error": "..."}

    Caller side
    -----------
    A unique consumer-group per process instance ensures every caller sees all
    reply messages and resolves pending futures by correlation_id.

    Server side
    -----------
    A stable consumer-group per service name ensures that multiple replicas of
    the same service share the load via Kafka's partition assignment.
    """

    def __init__(
        self,
        bus: KafkaBus,
        service_name: str,
        timeout: float = 30.0,
    ) -> None:
        self._bus = bus
        self._service_name = service_name
        self._timeout = timeout
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._reply_consumer: AIOKafkaConsumer | None = None
        self._dispatch_task: asyncio.Task[None] | None = None

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Open the reply consumer and start the background dispatch loop."""
        # Each process instance gets its own consumer group so it sees all replies
        group_id = f"rpc-caller-{self._service_name}-{uuid.uuid4().hex}"
        self._reply_consumer = await self._bus.subscribe(
            TOPIC_REPLIES,
            group_id=group_id,
            auto_offset_reset="latest",
        )
        self._dispatch_task = asyncio.create_task(self._dispatch_replies())

    async def stop(self) -> None:
        """Cancel the dispatch loop and close the reply consumer."""
        if self._dispatch_task is not None:
            self._dispatch_task.cancel()
            try:
                await self._dispatch_task
            except asyncio.CancelledError:
                pass
            self._dispatch_task = None

        if self._reply_consumer is not None:
            await self._reply_consumer.stop()
            self._reply_consumer = None

    # ── Caller API ─────────────────────────────────────────────────────────────

    async def call(
        self,
        destination: str,
        payload: dict[str, Any],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Publish a request to *destination* and block until the reply arrives."""
        msg_id = uuid.uuid4().hex
        loop = asyncio.get_event_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[msg_id] = future

        envelope = KafkaEnvelope(
            msg_type="request",
            source=self._service_name,
            destination=destination,
            correlation_id=msg_id,
            payload=payload,
        )
        topic = f"{TOPIC_REQUESTS}.{destination}"

        try:
            await self._bus.publish(topic, envelope)
            return await asyncio.wait_for(future, timeout=timeout or self._timeout)
        finally:
            self._pending.pop(msg_id, None)

    # ── Server API ─────────────────────────────────────────────────────────────

    async def serve(
        self,
        handler: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
    ) -> None:
        """Consume requests for this service, invoke *handler*, publish replies.

        Runs indefinitely; cancel the task to stop serving.
        """
        topic = f"{TOPIC_REQUESTS}.{self._service_name}"
        # Stable group so multiple replicas share the request queue
        group_id = f"rpc-server-{self._service_name}"
        consumer = await self._bus.subscribe(
            topic, group_id=group_id, auto_offset_reset="earliest"
        )
        try:
            async for msg in consumer:
                raw: dict[str, Any] = {}
                try:
                    raw = json.loads(msg.value)
                    result = await handler(raw.get("payload", {}))
                    reply = KafkaEnvelope(
                        msg_type="reply",
                        source=self._service_name,
                        destination=raw.get("source", ""),
                        correlation_id=raw.get("correlation_id", ""),
                        payload={"result": result},
                    )
                except Exception as exc:  # noqa: BLE001
                    cid = raw.get("correlation_id", "")
                    src = raw.get("source", "unknown")
                    reply = KafkaEnvelope(
                        msg_type="reply",
                        source=self._service_name,
                        destination=raw.get("source", ""),
                        correlation_id=cid,
                        payload={
                            "error": f"{type(exc).__name__}: {exc}",
                            "source": src,
                        },
                    )
                await self._bus.publish(TOPIC_REPLIES, reply)
        except asyncio.CancelledError:
            pass
        finally:
            await consumer.stop()

    # ── Internal ───────────────────────────────────────────────────────────────

    async def _dispatch_replies(self) -> None:
        """Background loop: match incoming replies to pending futures."""
        assert self._reply_consumer is not None
        try:
            async for msg in self._reply_consumer:
                try:
                    data = json.loads(msg.value)
                except Exception:  # noqa: BLE001
                    continue

                cid = data.get("correlation_id")
                if not cid or cid not in self._pending:
                    continue

                fut = self._pending[cid]
                if fut.done():
                    continue

                inner = data.get("payload", {})
                if "error" in inner:
                    fut.set_exception(RuntimeError(inner["error"]))
                else:
                    fut.set_result(inner.get("result", {}))
        except asyncio.CancelledError:
            pass
