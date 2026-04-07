"""Service self-registration via Kafka.

At startup each service calls registry.register() to publish its name, host,
and port to the inboxpilot.registry topic.  Any observer (Platform, dashboards)
can consume that topic to track what is running and where.

Routing for inter-service calls is topic-based (not IP/port based), so the
registration record is informational.  No service ever hard-codes another
service's address.
"""
from __future__ import annotations

import os
import socket
from datetime import datetime, timezone

from kafka.bus import KafkaBus
from kafka.protocol import TOPIC_REGISTRY, KafkaEnvelope


class ServiceRegistry:
    """Publish service-registration events to the Kafka registry topic."""

    def __init__(self, bus: KafkaBus, service_name: str) -> None:
        self._bus = bus
        self._service_name = service_name

    async def register(
        self,
        host: str | None = None,
        port: int | None = None,
    ) -> None:
        """Broadcast this service's identity and location.

        *host* defaults to the container's hostname.
        *port* defaults to the ``PORT`` environment variable (or 8000).
        """
        resolved_host = host or socket.gethostname()
        resolved_port = port or int(os.getenv("PORT", "8000"))

        envelope = KafkaEnvelope(
            msg_type="register",
            source=self._service_name,
            payload={
                "service_name": self._service_name,
                "host": resolved_host,
                "port": resolved_port,
                "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            },
        )
        await self._bus.publish(TOPIC_REGISTRY, envelope)
