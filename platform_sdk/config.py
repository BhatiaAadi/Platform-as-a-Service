from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(slots=True)
class ComponentDefinition:
    """Declared in ``config.yaml``. Replica counts are set only at deploy time."""

    component_id: str
    kind: str
    class_path: str
    instances: int = 1  # placeholder; always overridden by deploy-time ``instances.yaml``
    route: str = ""
    expose_http: bool = False
    settings: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AppConfig:
    app_id: str
    entrypoint: str
    entrypoint_path: str
    broker_mode: str
    kafka: dict[str, Any]
    components: list[ComponentDefinition]
    raw: dict[str, Any]

    def component_map(self) -> dict[str, ComponentDefinition]:
        return {item.component_id: item for item in self.components}


def _as_dict(value: Any, *, label: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a mapping")
    return value


def load_app_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("config.yaml must parse to a YAML mapping")

    app_cfg = _as_dict(raw.get("app"), label="app")
    platform_cfg = _as_dict(raw.get("platform"), label="platform")
    messaging_cfg = _as_dict(raw.get("messaging"), label="messaging")
    kafka_cfg = _as_dict(messaging_cfg.get("kafka"), label="messaging.kafka")
    components_cfg = _as_dict(raw.get("components"), label="components")

    app_id = str(app_cfg.get("app_id", "app")).strip() or "app"
    entrypoint = str(app_cfg.get("entrypoint", "orchestrator")).strip() or "orchestrator"
    entrypoint_path = str(app_cfg.get("entrypoint_path", "/")).strip() or "/"
    if not entrypoint_path.startswith("/"):
        entrypoint_path = f"/{entrypoint_path}"
    broker_mode = str(platform_cfg.get("broker", "local_mock")).strip() or "local_mock"

    components: list[ComponentDefinition] = []
    for component_id, spec in components_cfg.items():
        spec_map = _as_dict(spec, label=f"components.{component_id}")
        if "command" in spec_map:
            raise ValueError(
                f"components.{component_id} must not declare 'command'; "
                "the platform starts components from class_path only."
            )
        if "instances" in spec_map:
            raise ValueError(
                f"components.{component_id} must not declare 'instances'; "
                "set replica counts at deploy time (API: instances map, persisted as instances.yaml)."
            )
        class_path = str(spec_map.get("class_path", "")).strip()
        if not class_path:
            raise ValueError(f"components.{component_id}.class_path is required")
        kind = str(spec_map.get("kind", "")).strip().lower()
        if kind not in {"service", "agent", "tool"}:
            raise ValueError(
                f"components.{component_id}.kind must be one of service, agent, tool"
            )
        route = str(spec_map.get("route", "")).strip()
        expose_http = bool(spec_map.get("expose_http", False))
        settings = _as_dict(spec_map.get("settings"), label=f"components.{component_id}.settings")
        components.append(
            ComponentDefinition(
                component_id=str(component_id),
                kind=kind,
                class_path=class_path,
                instances=1,
                route=route,
                expose_http=expose_http,
                settings=settings,
            )
        )

    if entrypoint not in {item.component_id for item in components}:
        raise ValueError(f"app.entrypoint '{entrypoint}' is not declared in components")

    return AppConfig(
        app_id=app_id,
        entrypoint=entrypoint,
        entrypoint_path=entrypoint_path,
        broker_mode=broker_mode,
        kafka=kafka_cfg,
        components=components,
        raw=raw,
    )
