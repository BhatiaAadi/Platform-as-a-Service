"""JSON status timeline for the web UI (and telemetry on each append)."""

from __future__ import annotations

import json
from typing import Any

try:
    from .observability.telemetry_hub import emit_telemetry
except ImportError:  # pragma: no cover
    from observability.telemetry_hub import emit_telemetry

from .paths import DATA_DIR, STATUS_FILE


def load_status() -> list[dict[str, Any]]:
    if not STATUS_FILE.exists():
        return []
    return json.loads(STATUS_FILE.read_text(encoding="utf-8"))


def save_status(items: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_FILE.write_text(json.dumps(items[-200:], indent=2), encoding="utf-8")


def append_status(step: str, detail: str | None = None) -> None:
    items = load_status()
    entry: dict[str, Any] = {"step": step}
    if detail:
        entry["detail"] = detail
    items.append(entry)
    save_status(items)
    emit_telemetry(
        component_type="Master",
        tenant_id="system",
        node_id="platform-service",
        service="platform.status",
        message=step,
        status="info",
        payload={"detail": detail} if detail else {},
    )
