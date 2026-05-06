from __future__ import annotations

import asyncio
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .broker import LocalMockManager, PlatformClient, PlatformTransportSettings, get_local_mock_manager
from .config import DEFAULT_BROKER_MODE, DEFAULT_MESSAGING_CONFIG
from .state_store import NamespacedStateStore
from .telemetry import emit_telemetry


@dataclass(slots=True)
class ComponentContext:
    tenant_id: str
    node_id: str
    component_id: str
    instance_id: str
    component_kind: str
    app_config: dict[str, Any] = field(default_factory=dict)
    component_config: dict[str, Any] = field(default_factory=dict)
    state_root: str | None = None

    @property
    def app_id(self) -> str:
        app = self.app_config.get("app", {})
        if isinstance(app, dict):
            return str(app.get("app_id", "app")).strip() or "app"
        return "app"


class BaseComponent(ABC):
    component_kind = "component"

    def __init__(
        self,
        context: ComponentContext,
        *,
        broker: PlatformClient | None = None,
        mock_manager: LocalMockManager | None = None,
    ) -> None:
        self.context = context
        self._mock_manager = mock_manager or get_local_mock_manager()
        messaging = context.app_config.get("messaging", {})
        if not isinstance(messaging, dict):
            messaging = {}
        kafka = messaging.get("kafka", {})
        if not isinstance(kafka, dict):
            kafka = {}
        platform = context.app_config.get("platform", {})
        if not isinstance(platform, dict):
            platform = {}
        self._broker = broker or PlatformClient(
            PlatformTransportSettings(
                mode=str(platform.get("broker", DEFAULT_BROKER_MODE)),
                tenant_id=context.tenant_id,
                app_id=context.app_id,
                bootstrap_servers=str(
                    kafka.get(
                        "bootstrap_servers",
                        DEFAULT_MESSAGING_CONFIG["kafka"]["bootstrap_servers"],
                    )
                ),
                request_topic=str(
                    messaging.get("request_topic", DEFAULT_MESSAGING_CONFIG["request_topic"])
                ),
                response_topic=str(
                    messaging.get("response_topic", DEFAULT_MESSAGING_CONFIG["response_topic"])
                ),
                trace_topic=str(
                    messaging.get("trace_topic", DEFAULT_MESSAGING_CONFIG["trace_topic"])
                ),
            ),
            node_id=context.node_id,
            mock_manager=self._mock_manager,
        )
        self._started = False

    @property
    def state(self) -> NamespacedStateStore:
        return NamespacedStateStore(self.context.tenant_id, root=self.context.state_root)

    async def start(self) -> None:
        if self._started:
            return
        self._mock_manager.register(
            tenant_id=self.context.tenant_id,
            app_id=self.context.app_id,
            component_kind=self.context.component_kind,
            component_name=self.context.component_id,
            instance_id=self.context.instance_id,
            node_id=self.context.node_id,
            handler=self.handle_message,
        )
        self._started = True
        self.emit(
            message="component started",
            status="started",
            payload={"instance_id": self.context.instance_id},
        )

    async def stop(self) -> None:
        if not self._started:
            return
        self._mock_manager.deregister(
            tenant_id=self.context.tenant_id,
            app_id=self.context.app_id,
            component_kind=self.context.component_kind,
            component_name=self.context.component_id,
            instance_id=self.context.instance_id,
        )
        self._started = False
        self.emit(
            message="component stopped",
            status="stopped",
            payload={"instance_id": self.context.instance_id},
        )

    def emit(
        self,
        *,
        message: str,
        status: str,
        payload: dict[str, Any] | None = None,
        trace_id: str = "",
    ) -> None:
        emit_telemetry(
            component_type=self.context.component_kind.title(),
            tenant_id=self.context.tenant_id,
            node_id=self.context.node_id,
            service=self.context.component_id,
            trace_id=trace_id,
            message=message,
            status=status,
            payload=payload or {},
        )

    async def call_agent(
        self,
        name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._broker.call_agent(name, trace_id, payload, target_app_id=target_app_id)

    async def call_tool(
        self,
        name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._broker.call_tool(name, trace_id, payload, target_app_id=target_app_id)

    async def call_service(
        self,
        name: str,
        trace_id: str,
        payload: dict[str, Any],
        *,
        target_app_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._broker.call_service(name, trace_id, payload, target_app_id=target_app_id)

    async def emit_trace(self, trace_id: str, source: str, event: dict[str, Any]) -> None:
        await self._broker.emit_trace(trace_id, source, event)

    async def handle_message(self, trace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.emit(message="message received", status="running", payload=payload, trace_id=trace_id)
        outcome = self.handle(trace_id, payload)
        data = await outcome if asyncio.iscoroutine(outcome) else outcome
        if not isinstance(data, dict):
            data = {"value": data}
        self.emit(message="message handled", status="ok", payload=data, trace_id=trace_id)
        return data

    @abstractmethod
    async def handle(self, trace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class BaseAgent(BaseComponent):
    component_kind = "agent"


class BaseTool(BaseComponent):
    component_kind = "tool"


class BaseService(BaseComponent):
    component_kind = "service"


def new_component_context(
    *,
    tenant_id: str,
    node_id: str,
    component_id: str,
    component_kind: str,
    app_config: dict[str, Any],
    component_config: dict[str, Any],
    state_root: str | None = None,
) -> ComponentContext:
    return ComponentContext(
        tenant_id=tenant_id,
        node_id=node_id,
        component_id=component_id,
        component_kind=component_kind,
        instance_id=f"{component_id}-{uuid.uuid4().hex[:8]}",
        app_config=app_config,
        component_config=component_config,
        state_root=state_root,
    )
