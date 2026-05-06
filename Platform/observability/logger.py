from __future__ import annotations

import json
import logging
from typing import Any

from platform_sdk.telemetry import emit_telemetry


class StructuredTelemetryLogger:
    def __init__(
        self,
        *,
        name: str,
        component_type: str,
        tenant_id: str = "system",
        node_id: str = "local",
        service: str = "",
    ) -> None:
        self._name = name
        self._component_type = component_type
        self._tenant_id = tenant_id
        self._node_id = node_id
        self._service = service or name
        self._logger = logging.getLogger(name)
        if not self._logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(handler)
            self._logger.propagate = False
        self._logger.setLevel(logging.INFO)

    def _log(self, level: int, message: str, *, status: str, payload: dict[str, Any] | None = None) -> None:
        event = emit_telemetry(
            component_type=self._component_type,
            tenant_id=self._tenant_id,
            node_id=self._node_id,
            service=self._service,
            message=message,
            status=status,
            payload=payload or {},
        )
        self._logger.log(level, json.dumps(event.to_dict(), ensure_ascii=True, sort_keys=True))

    def info(self, message: str, *, payload: dict[str, Any] | None = None) -> None:
        self._log(logging.INFO, message, status="info", payload=payload)

    def warning(self, message: str, *, payload: dict[str, Any] | None = None) -> None:
        self._log(logging.WARNING, message, status="warning", payload=payload)

    def error(self, message: str, *, payload: dict[str, Any] | None = None) -> None:
        self._log(logging.ERROR, message, status="error", payload=payload)


def get_structured_logger(
    name: str,
    *,
    component_type: str,
    tenant_id: str = "system",
    node_id: str = "local",
    service: str = "",
) -> StructuredTelemetryLogger:
    return StructuredTelemetryLogger(
        name=name,
        component_type=component_type,
        tenant_id=tenant_id,
        node_id=node_id,
        service=service,
    )
