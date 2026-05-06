from __future__ import annotations

import json
from typing import Any

try:
    from ..observability.telemetry_hub import emit_telemetry
except ImportError:  # pragma: no cover - script execution fallback
    from observability.telemetry_hub import emit_telemetry

from .config import ACTIVE_FILE, CURRENT_FILE, DATA_DIR, STATUS_FILE


def load_active() -> dict[str, Any] | None:
    if not ACTIVE_FILE.exists():
        return None
    return json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))


def save_active(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_current() -> dict[str, Any] | None:
    if not CURRENT_FILE.exists():
        return None
    return json.loads(CURRENT_FILE.read_text(encoding="utf-8"))


def save_current(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CURRENT_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def clear_current() -> None:
    if CURRENT_FILE.exists():
        CURRENT_FILE.unlink()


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
