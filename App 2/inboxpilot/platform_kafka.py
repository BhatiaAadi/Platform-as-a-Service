from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from platform_sdk import BrokerClient, BrokerSettings


@dataclass(frozen=True)
class KafkaInterfaceConfig:
    mode: str
    bootstrap_servers: str
    request_topic: str
    response_topic: str
    trace_topic: str


def load_kafka_interface_config(config: dict[str, Any]) -> KafkaInterfaceConfig:
    messaging = config.get("messaging", {}) if isinstance(config, dict) else {}
    kafka_cfg = messaging.get("kafka", {}) if isinstance(messaging, dict) else {}
    return KafkaInterfaceConfig(
        mode=str(config.get("platform", {}).get("broker", "local_mock")),
        bootstrap_servers=str(kafka_cfg.get("bootstrap_servers", "localhost:9092")),
        request_topic=str(messaging.get("request_topic", "platform.requests")),
        response_topic=str(messaging.get("response_topic", "platform.responses")),
        trace_topic=str(messaging.get("trace_topic", "platform.trace")),
    )


class KafkaInterfaceClient(BrokerClient):
    def __init__(
        self,
        settings: KafkaInterfaceConfig,
        client_id: str | None = None,
        *,
        use_lb: bool = True,
        lb_url: str | None = None,
    ) -> None:
        del client_id, use_lb, lb_url
        super().__init__(
            BrokerSettings(
                mode=settings.mode,
                tenant_id="legacy",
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


class KafkaInterfaceWorker:
    def __init__(self, *args, **kwargs) -> None:
        del args, kwargs
        raise RuntimeError(
            "KafkaInterfaceWorker is deprecated. Use platform_sdk base classes and WorkerNode."
        )
