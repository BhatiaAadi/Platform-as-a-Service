from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .telemetry import emit_telemetry


Handler = Callable[[str, dict[str, Any]], dict[str, Any] | Awaitable[dict[str, Any]]]


def _safe_token(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_.-]+", "-", value.strip())
    compact = "-".join(part for part in cleaned.split("-") if part)
    return compact or "default"


@dataclass(slots=True)
class PlatformTransportSettings:
    """Transport and tenancy for RPC between components (local mock or Kafka)."""

    mode: str = "local_mock"
    tenant_id: str = "system"
    app_id: str = ""
    bootstrap_servers: str = "localhost:9092"
    request_topic: str = "platform.requests"
    response_topic: str = "platform.responses"
    trace_topic: str = "platform.trace"

    def namespaced_topic(self, topic: str) -> str:
        return f"{_safe_token(self.tenant_id)}.{topic}"

    def namespaced_group(self, group_id: str) -> str:
        return f"{_safe_token(self.tenant_id)}.{group_id}"


# Back-compat name used across the codebase
BrokerSettings = PlatformTransportSettings


class LocalMockManager:
    """In-process routing keyed by (tenant, app, kind, name) for local tests without Kafka."""

    def __init__(self) -> None:
        self._routes: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
        self._cursors: dict[tuple[str, str, str, str], int] = {}

    def register(
        self,
        *,
        tenant_id: str,
        app_id: str,
        component_kind: str,
        component_name: str,
        instance_id: str,
        node_id: str,
        handler: Handler,
    ) -> None:
        aid = app_id.strip() or "app"
        key = (tenant_id, aid, component_kind, component_name)
        route = {
            "instance_id": instance_id,
            "node_id": node_id,
            "handler": handler,
        }
        self._routes.setdefault(key, []).append(route)
        emit_telemetry(
            component_type=component_kind.title(),
            tenant_id=tenant_id,
            node_id=node_id,
            service=component_name,
            status="registered",
            message=f"registered {app_id}.{component_kind}.{component_name}",
            payload={"instance_id": instance_id, "app_id": aid},
        )

    def deregister(
        self,
        *,
        tenant_id: str,
        app_id: str,
        component_kind: str,
        component_name: str,
        instance_id: str,
    ) -> None:
        aid = app_id.strip() or "app"
        key = (tenant_id, aid, component_kind, component_name)
        routes = self._routes.get(key, [])
        remaining = [item for item in routes if item["instance_id"] != instance_id]
        if remaining:
            self._routes[key] = remaining
        elif key in self._routes:
            self._routes.pop(key, None)

    def instances(
        self,
        *,
        tenant_id: str,
        app_id: str,
        component_kind: str,
        component_name: str,
    ) -> list[dict[str, Any]]:
        aid = app_id.strip() or "app"
        key = (tenant_id, aid, component_kind, component_name)
        routes = self._routes.get(key, [])
        return [
            {
                "instance_id": item["instance_id"],
                "node_id": item["node_id"],
            }
            for item in routes
        ]

    async def call(
        self,
        *,
        tenant_id: str,
        app_id: str,
        component_kind: str,
        component_name: str,
        trace_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        aid = app_id.strip() or "app"
        key = (tenant_id, aid, component_kind, component_name)
        routes = self._routes.get(key, [])
        if not routes:
            raise RuntimeError(
                f"No route registered for tenant={tenant_id} app={aid} "
                f"target={component_kind}.{component_name}"
            )

        cursor = self._cursors.get(key, 0) % len(routes)
        self._cursors[key] = cursor + 1
        route = routes[cursor]
        instance_id = str(route["instance_id"])
        node_id = str(route["node_id"])
        emit_telemetry(
            component_type="Platform",
            tenant_id=tenant_id,
            node_id=node_id,
            service=f"{aid}.{component_kind}.{component_name}",
            status="dispatch",
            trace_id=trace_id,
            message=f"dispatching to {instance_id}",
            payload={"payload": payload, "app_id": aid},
        )
        outcome = route["handler"](trace_id, payload)
        data = await outcome if asyncio.iscoroutine(outcome) else outcome
        if not isinstance(data, dict):
            data = {"value": data}
        emit_telemetry(
            component_type="Platform",
            tenant_id=tenant_id,
            node_id=node_id,
            service=f"{aid}.{component_kind}.{component_name}",
            status="response",
            trace_id=trace_id,
            message=f"response from {instance_id}",
            payload={"payload": data, "app_id": aid},
        )
        return data


_LOCAL_MOCK_MANAGER = LocalMockManager()


def get_local_mock_manager() -> LocalMockManager:
    return _LOCAL_MOCK_MANAGER


class StreamingTransportBackend:
    """Kafka-backed RPC (optional dependency: aiokafka)."""

    def __init__(self, settings: PlatformTransportSettings) -> None:
        self._settings = settings

    def namespaced_topic(self, topic: str) -> str:
        return self._settings.namespaced_topic(topic)

    def namespaced_group(self, group_id: str) -> str:
        return self._settings.namespaced_group(group_id)

    async def call(
        self,
        *,
        app_id: str,
        component_kind: str,
        component_name: str,
        trace_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            from aiokafka import AIOKafkaConsumer, AIOKafkaProducer  # type: ignore
        except ImportError as exc:
            raise RuntimeError("aiokafka is required for kafka transport mode") from exc

        request_topic = self.namespaced_topic(self._settings.request_topic)
        response_topic = self.namespaced_topic(self._settings.response_topic)
        request_id = uuid.uuid4().hex
        producer = AIOKafkaProducer(
            bootstrap_servers=self._settings.bootstrap_servers,
            value_serializer=lambda value: json.dumps(value).encode("utf-8"),
        )
        consumer = AIOKafkaConsumer(
            response_topic,
            bootstrap_servers=self._settings.bootstrap_servers,
            group_id=self.namespaced_group(f"rpc-client-{request_id}"),
            auto_offset_reset="latest",
            value_deserializer=lambda raw: json.loads(raw.decode("utf-8")),
        )
        await producer.start()
        await consumer.start()
        try:
            await producer.send_and_wait(
                request_topic,
                {
                    "request_id": request_id,
                    "target_app_id": app_id,
                    "target_kind": component_kind,
                    "target_name": component_name,
                    "trace_id": trace_id,
                    "payload": payload,
                },
            )
            async for message in consumer:
                value = message.value
                if value.get("request_id") != request_id:
                    continue
                if not bool(value.get("ok", True)):
                    raise RuntimeError(str(value.get("error", "unknown transport error")))
                data = value.get("data", {})
                return data if isinstance(data, dict) else {"value": data}
        finally:
            await consumer.stop()
            await producer.stop()
        raise RuntimeError("Transport did not receive a response")


# Back-compat
KafkaBroker = StreamingTransportBackend


class PlatformClient:
    """RPC client used by orchestrators and components (replaces legacy Kafka-only naming)."""

    def __init__(
        self,
        settings: PlatformTransportSettings,
        *,
        node_id: str = "local",
        mock_manager: LocalMockManager | None = None,
    ) -> None:
        self._settings = settings
        self._node_id = node_id
        self._mock_manager = mock_manager or get_local_mock_manager()
        self._stream = StreamingTransportBackend(settings)

    @property
    def tenant_id(self) -> str:
        return self._settings.tenant_id

    @property
    def app_id(self) -> str:
        return self._settings.app_id

    async def call(
        self,
        component_kind: str,
        component_name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        app_id = (target_app_id or self._settings.app_id or "app").strip() or "app"
        if self._settings.mode == "kafka":
            return await self._stream.call(
                app_id=app_id,
                component_kind=component_kind,
                component_name=component_name,
                trace_id=trace_id,
                payload=payload,
            )
        return await self._mock_manager.call(
            tenant_id=self._settings.tenant_id,
            app_id=app_id,
            component_kind=component_kind,
            component_name=component_name,
            trace_id=trace_id,
            payload=payload,
        )

    async def call_agent(
        self,
        name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        return await self.call("agent", name, trace_id, payload, target_app_id=target_app_id)

    async def call_tool(
        self,
        name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        return await self.call("tool", name, trace_id, payload, target_app_id=target_app_id)

    async def call_service(
        self,
        name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        return await self.call("service", name, trace_id, payload, target_app_id=target_app_id)

    async def emit_trace(self, trace_id: str, source: str, event: dict[str, Any]) -> None:
        emit_telemetry(
            component_type="Trace",
            tenant_id=self._settings.tenant_id,
            node_id=self._node_id,
            service=source,
            trace_id=trace_id,
            status="trace",
            message=f"trace event from {source}",
            payload=event,
        )


BrokerClient = PlatformClient
