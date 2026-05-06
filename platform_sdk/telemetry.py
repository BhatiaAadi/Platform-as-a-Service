from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any


_WRITE_LOCK = Lock()


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def telemetry_dir(root: str | os.PathLike[str] | None = None) -> Path:
    if root is not None:
        return Path(root)
    configured = os.getenv("PLATFORM_TELEMETRY_DIR", "").strip()
    if configured:
        return Path(configured)
    return _repo_root() / "Platform" / "data" / "telemetry"


def telemetry_file(root: str | os.PathLike[str] | None = None) -> Path:
    return telemetry_dir(root) / "events.jsonl"


@dataclass(slots=True)
class TelemetryEvent:
    timestamp: str
    component_type: str
    tenant_id: str
    node_id: str
    message: str
    status: str
    service: str = ""
    trace_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{int((time.time() % 1) * 1000):03d}Z"


def emit_telemetry(
    *,
    component_type: str,
    tenant_id: str = "system",
    node_id: str = "local",
    message: str,
    status: str,
    service: str = "",
    trace_id: str = "",
    payload: dict[str, Any] | None = None,
    root: str | os.PathLike[str] | None = None,
) -> TelemetryEvent:
    event = TelemetryEvent(
        timestamp=_utc_timestamp(),
        component_type=component_type,
        tenant_id=tenant_id or "system",
        node_id=node_id or "local",
        message=message,
        status=status,
        service=service or "",
        trace_id=trace_id or "",
        payload=payload or {},
    )
    path = telemetry_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(event.to_dict(), ensure_ascii=True, sort_keys=True)
    with _WRITE_LOCK:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.write("\n")
    return event


def read_telemetry(
    *,
    tenant_id: str | None = None,
    node_id: str | None = None,
    component_type: str | None = None,
    service: str | None = None,
    status: str | None = None,
    limit: int | None = 200,
    root: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    path = telemetry_file(root)
    if not path.exists():
        return []

    matches: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            try:
                item = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if tenant_id and item.get("tenant_id") != tenant_id:
                continue
            if node_id and item.get("node_id") != node_id:
                continue
            if component_type and item.get("component_type") != component_type:
                continue
            if service and item.get("service") != service:
                continue
            if status and item.get("status") != status:
                continue
            matches.append(item)
    if limit is None or limit <= 0:
        return matches
    return matches[-limit:]


def clear_telemetry(root: str | os.PathLike[str] | None = None) -> None:
    path = telemetry_file(root)
    if path.exists():
        path.unlink()
