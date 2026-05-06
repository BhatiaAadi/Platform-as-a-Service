"""Optional adapter from app YAML to :class:`platform_sdk.PlatformTransportSettings`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from platform_sdk import PlatformClient, PlatformTransportSettings


@dataclass(frozen=True)
class PlatformInterfaceConfig:
    mode: str
    bootstrap_servers: str
    request_topic: str
    response_topic: str
    trace_topic: str
    app_id: str = ""


def load_platform_interface_config(config: dict[str, Any]) -> PlatformInterfaceConfig:
    messaging = config.get("messaging", {}) if isinstance(config, dict) else {}
    kafka_cfg = messaging.get("kafka", {}) if isinstance(messaging, dict) else {}
    app = config.get("app", {}) if isinstance(config, dict) else {}
    return PlatformInterfaceConfig(
        mode=str(config.get("platform", {}).get("broker", "local_mock")),
        bootstrap_servers=str(kafka_cfg.get("bootstrap_servers", "localhost:9092")),
        request_topic=str(messaging.get("request_topic", "platform.requests")),
        response_topic=str(messaging.get("response_topic", "platform.responses")),
        trace_topic=str(messaging.get("trace_topic", "platform.trace")),
        app_id=str(app.get("app_id", "")).strip(),
    )


class PlatformInterfaceClient(PlatformClient):
    """Maps :class:`PlatformInterfaceConfig` into :class:`PlatformTransportSettings`."""

    def __init__(
        self,
        settings: PlatformInterfaceConfig,
        *,
        tenant_id: str,
        client_id: str | None = None,
    ) -> None:
        del client_id
        super().__init__(
            PlatformTransportSettings(
                mode=settings.mode,
                tenant_id=tenant_id,
                app_id=settings.app_id or "app",
                bootstrap_servers=settings.bootstrap_servers,
                request_topic=settings.request_topic,
                response_topic=settings.response_topic,
                trace_topic=settings.trace_topic,
            )
        )

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None
