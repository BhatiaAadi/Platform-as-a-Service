from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
import httpx

from inboxpilot.logging_utils import get_logger


def _kafka_retry_config() -> tuple[int, float]:
    retries = int(os.getenv("KAFKA_STARTUP_RETRIES", "30"))
    delay_seconds = float(os.getenv("KAFKA_RETRY_DELAY_SECONDS", "2.0"))
    return retries, delay_seconds


def _json_log(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=True, sort_keys=True)
    except TypeError:
        return str(value)


def _safe_token(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]+", "-", value)
    compact = "-".join(part for part in cleaned.split("-") if part)
    return compact or "instance"


@dataclass(frozen=True)
class KafkaInterfaceConfig:
    bootstrap_servers: str
    request_topic: str = "inboxpilot-rpc-requests"
    response_topic: str = "inboxpilot-rpc-responses"
    trace_topic: str = "inboxpilot-trace"
    request_timeout_ms: int = 30000


def load_kafka_interface_config(config: dict[str, Any]) -> KafkaInterfaceConfig:
    kafka_cfg = config.get("kafka", {}) if isinstance(config, dict) else {}
    if not isinstance(kafka_cfg, dict):
        raise RuntimeError("config.kafka must be a mapping")

    bootstrap_servers = str(kafka_cfg.get("bootstrap_servers", "")).strip()
    if not bootstrap_servers:
        raise RuntimeError("Missing required config: kafka.bootstrap_servers")

    timeout_raw = kafka_cfg.get("request_timeout_ms", 30000)
    try:
        request_timeout_ms = int(timeout_raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("config.kafka.request_timeout_ms must be an integer") from exc

    return KafkaInterfaceConfig(
        bootstrap_servers=bootstrap_servers,
        request_topic=str(kafka_cfg.get("request_topic", "inboxpilot-rpc-requests")),
        response_topic=str(kafka_cfg.get("response_topic", "inboxpilot-rpc-responses")),
        trace_topic=str(kafka_cfg.get("trace_topic", "inboxpilot-trace")),
        request_timeout_ms=request_timeout_ms,
    )


class KafkaInterfaceClient:
    def __init__(
        self,
        settings: KafkaInterfaceConfig,
        client_id: str | None = None,
        *,
        use_lb: bool = True,
        lb_url: str | None = None,
    ) -> None:
        self._settings = settings
        self._client_id = client_id or str(uuid.uuid4())
        self._use_lb = use_lb
        resolved_lb = (lb_url if lb_url is not None else os.getenv("LB_URL", "")).strip()
        self._lb_url = resolved_lb.rstrip("/")
        self._producer: AIOKafkaProducer | None = None
        self._consumer: AIOKafkaConsumer | None = None
        self._response_task: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._logger = get_logger("platform.kafka.client")

    async def start(self) -> None:
        if self._producer is not None and self._consumer is not None:
            return

        retries, delay_seconds = _kafka_retry_config()
        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            producer = AIOKafkaProducer(
                bootstrap_servers=self._settings.bootstrap_servers,
                value_serializer=lambda value: json.dumps(value).encode("utf-8"),
            )
            consumer = AIOKafkaConsumer(
                self._settings.response_topic,
                bootstrap_servers=self._settings.bootstrap_servers,
                group_id=f"inboxpilot-rpc-client-{self._client_id}",
                auto_offset_reset="latest",
                value_deserializer=lambda raw: json.loads(raw.decode("utf-8")),
                enable_auto_commit=True,
            )
            try:
                await producer.start()
                await consumer.start()
                self._producer = producer
                self._consumer = consumer
                break
            except Exception as exc:
                last_error = exc
                await producer.stop()
                await consumer.stop()
                if attempt == retries:
                    break
                await asyncio.sleep(delay_seconds)

        if self._producer is None or self._consumer is None:
            raise RuntimeError(
                f"Unable to connect Kafka client after {retries} attempts at "
                f"{self._settings.bootstrap_servers}"
            ) from last_error
        if self._response_task is None:
            self._response_task = asyncio.create_task(self._response_loop())
        self._logger.info(
            "Kafka interface client started bootstrap=%s",
            self._settings.bootstrap_servers,
        )

    async def stop(self) -> None:
        if self._response_task is not None:
            self._response_task.cancel()
            try:
                await self._response_task
            except asyncio.CancelledError:
                pass
            self._response_task = None

        for fut in list(self._pending.values()):
            if not fut.done():
                fut.cancel()
        self._pending.clear()

        if self._consumer is not None:
            await self._consumer.stop()
            self._consumer = None
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None

    async def _response_loop(self) -> None:
        assert self._consumer is not None
        async for message in self._consumer:
            envelope = message.value
            if not isinstance(envelope, dict):
                continue
            req_id = str(envelope.get("request_id", "")).strip()
            if not req_id:
                continue
            fut = self._pending.get(req_id)
            if fut is not None and not fut.done():
                fut.set_result(envelope)

    async def call(
        self,
        target_kind: str,
        target_name: str,
        trace_id: str,
        payload: dict[str, Any],
        timeout_ms: int | None = None,
        *,
        target_instance: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        if self._use_lb and self._lb_url:
            return await self._call_via_lb(
                target_kind=target_kind,
                target_name=target_name,
                trace_id=trace_id,
                payload=payload,
                timeout_ms=timeout_ms,
                request_id=request_id,
            )
        return await self._direct_call(
            target_kind=target_kind,
            target_name=target_name,
            trace_id=trace_id,
            payload=payload,
            timeout_ms=timeout_ms,
            target_instance=target_instance,
            request_id=request_id,
        )

    async def _direct_call(
        self,
        target_kind: str,
        target_name: str,
        trace_id: str,
        payload: dict[str, Any],
        timeout_ms: int | None = None,
        *,
        target_instance: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        await self.start()
        assert self._producer is not None
        assert self._consumer is not None

        req_id = request_id or str(uuid.uuid4())
        request = {
            "request_id": req_id,
            "trace_id": trace_id,
            "target_kind": target_kind,
            "target_name": target_name,
            "payload": payload,
        }
        if target_instance:
            request["target_instance"] = target_instance
        self._logger.info("kafka_rpc_request %s", _json_log(request))

        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = future

        await self._producer.send_and_wait(self._settings.request_topic, request)

        max_wait_ms = timeout_ms if timeout_ms is not None else self._settings.request_timeout_ms
        try:
            envelope = await asyncio.wait_for(future, timeout=max_wait_ms / 1000.0)
        except asyncio.TimeoutError as exc:
            raise TimeoutError(
                f"Kafka RPC timeout target={target_kind}.{target_name} request_id={req_id}"
            ) from exc
        finally:
            self._pending.pop(req_id, None)

        ok = bool(envelope.get("ok"))
        if not ok:
            error = str(envelope.get("error", "unknown error"))
            self._logger.error(
                "kafka_rpc_response_error request_id=%s trace_id=%s target=%s.%s error=%s",
                req_id,
                trace_id,
                target_kind,
                target_name,
                error,
            )
            raise RuntimeError(error)

        data = envelope.get("data", {})
        self._logger.info("kafka_rpc_response %s", _json_log(envelope))
        if isinstance(data, dict):
            return data
        return {"value": data}

    async def _call_via_lb(
        self,
        target_kind: str,
        target_name: str,
        trace_id: str,
        payload: dict[str, Any],
        timeout_ms: int | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        if not self._lb_url:
            raise RuntimeError("LB URL is not configured")
        req_id = request_id or str(uuid.uuid4())
        body: dict[str, Any] = {
            "request_id": req_id,
            "trace_id": trace_id,
            "target_kind": target_kind,
            "target_name": target_name,
            "payload": payload,
        }
        if timeout_ms is not None:
            body["timeout_ms"] = int(timeout_ms)
        timeout_seconds = (timeout_ms / 1000.0) if timeout_ms is not None else 35.0
        self._logger.info("lb_rpc_request %s", _json_log(body))
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds)) as client:
            response = await client.post(f"{self._lb_url}/rpc", json=body)
        if response.status_code >= 400:
            raise RuntimeError(f"LB call failed: {response.status_code} {response.text}")
        envelope = response.json()
        data = envelope.get("data", {})
        self._logger.info("lb_rpc_response %s", _json_log(envelope))
        if isinstance(data, dict):
            return data
        return {"value": data}

    async def call_agent(self, name: str, trace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.call("agent", name, trace_id, payload)

    async def call_tool(self, name: str, trace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.call("tool", name, trace_id, payload)

    async def emit_trace(self, trace_id: str, source: str, event: dict[str, Any]) -> None:
        await self.start()
        assert self._producer is not None
        envelope = {"trace_id": trace_id, "source": source, "event": event}
        self._logger.info("kafka_trace_emit %s", _json_log(envelope))
        await self._producer.send_and_wait(self._settings.trace_topic, envelope)


KafkaHandler = Callable[[str, dict[str, Any]], dict[str, Any] | Awaitable[dict[str, Any]]]


class KafkaInterfaceWorker:
    def __init__(
        self,
        settings: KafkaInterfaceConfig,
        target_kind: str,
        target_name: str,
        handler: KafkaHandler,
    ) -> None:
        self._settings = settings
        self._target_kind = target_kind
        self._target_name = target_name
        self._handler = handler
        pod_id = str(os.getenv("POD_ID", "pod-unknown")).strip()
        self._instance_id = f"{pod_id}-{target_kind}-{target_name}-{uuid.uuid4().hex[:8]}"
        self._lb_url = str(os.getenv("LB_URL", "")).strip().rstrip("/")
        self._producer: AIOKafkaProducer | None = None
        self._consumer: AIOKafkaConsumer | None = None
        self._task: asyncio.Task[None] | None = None
        self._lb_task: asyncio.Task[None] | None = None
        self._logger = get_logger(f"platform.kafka.worker.{target_kind}.{target_name}")

    async def start(self) -> None:
        if self._task is not None:
            return

        retries, delay_seconds = _kafka_retry_config()
        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            producer = AIOKafkaProducer(
                bootstrap_servers=self._settings.bootstrap_servers,
                value_serializer=lambda value: json.dumps(value).encode("utf-8"),
            )
            consumer = AIOKafkaConsumer(
                self._settings.request_topic,
                bootstrap_servers=self._settings.bootstrap_servers,
                group_id=(
                    f"inboxpilot-rpc-worker-"
                    f"{self._target_kind}-{self._target_name}-"
                    f"{_safe_token(self._instance_id)}"
                ),
                auto_offset_reset="latest",
                value_deserializer=lambda raw: json.loads(raw.decode("utf-8")),
                enable_auto_commit=True,
            )
            try:
                await producer.start()
                await consumer.start()
                self._producer = producer
                self._consumer = consumer
                break
            except Exception as exc:
                last_error = exc
                await producer.stop()
                await consumer.stop()
                if attempt == retries:
                    break
                await asyncio.sleep(delay_seconds)

        if self._producer is None or self._consumer is None:
            raise RuntimeError(
                f"Unable to connect Kafka worker after {retries} attempts at "
                f"{self._settings.bootstrap_servers}"
            ) from last_error

        self._task = asyncio.create_task(self._consume_loop())
        if self._lb_url:
            self._lb_task = asyncio.create_task(self._lb_heartbeat_loop())
        self._logger.info("Kafka interface worker started")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if self._lb_task is not None:
            self._lb_task.cancel()
            try:
                await self._lb_task
            except asyncio.CancelledError:
                pass
            self._lb_task = None

        if self._consumer is not None:
            await self._consumer.stop()
            self._consumer = None
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None

    async def _lb_heartbeat_loop(self) -> None:
        if not self._lb_url:
            return
        reg_payload = {
            "target_kind": self._target_kind,
            "target_name": self._target_name,
            "instance_id": self._instance_id,
            "pod_id": str(os.getenv("POD_ID", "")),
            "timestamp": time.time(),
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0)) as client:
            while True:
                try:
                    await client.post(f"{self._lb_url}/register", json=reg_payload)
                    break
                except Exception:
                    await asyncio.sleep(1.0)
            try:
                while True:
                    await asyncio.sleep(1.0)
                    hb_payload = {
                        "target_kind": self._target_kind,
                        "target_name": self._target_name,
                        "instance_id": self._instance_id,
                        "timestamp": time.time(),
                    }
                    try:
                        await client.post(f"{self._lb_url}/heartbeat", json=hb_payload)
                    except Exception:
                        continue
            finally:
                try:
                    await client.post(
                        f"{self._lb_url}/deregister",
                        json={
                            "target_kind": self._target_kind,
                            "target_name": self._target_name,
                            "instance_id": self._instance_id,
                        },
                    )
                except Exception:
                    pass

    async def _consume_loop(self) -> None:
        assert self._consumer is not None
        async for message in self._consumer:
            await self._handle_message(message.value)

    async def _handle_message(self, envelope: Any) -> None:
        if not isinstance(envelope, dict):
            return

        if envelope.get("target_kind") != self._target_kind:
            return
        if envelope.get("target_name") != self._target_name:
            return
        target_instance = str(envelope.get("target_instance", "")).strip()
        if target_instance and target_instance != self._instance_id:
            return

        request_id = str(envelope.get("request_id", ""))
        trace_id = str(envelope.get("trace_id", ""))
        payload = envelope.get("payload", {})
        if not isinstance(payload, dict):
            payload = {"value": payload}

        self._logger.info(
            "kafka_worker_request target=%s.%s payload=%s",
            self._target_kind,
            self._target_name,
            _json_log(
                {
                    "request_id": request_id,
                    "trace_id": trace_id,
                    "payload": payload,
                }
            ),
        )

        response: dict[str, Any]
        try:
            outcome = self._handler(trace_id, payload)
            if asyncio.iscoroutine(outcome):
                data = await outcome
            else:
                data = outcome
            if not isinstance(data, dict):
                data = {"value": data}
            response = {
                "request_id": request_id,
                "trace_id": trace_id,
                "ok": True,
                "data": data,
            }
        except Exception as exc:
            self._logger.exception("Worker handler failed")
            response = {
                "request_id": request_id,
                "trace_id": trace_id,
                "ok": False,
                "error": str(exc),
            }

        assert self._producer is not None
        self._logger.info(
            "kafka_worker_response target=%s.%s payload=%s",
            self._target_kind,
            self._target_name,
            _json_log(response),
        )
        await self._producer.send_and_wait(self._settings.response_topic, response)
