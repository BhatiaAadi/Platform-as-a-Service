from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from fastapi import HTTPException

from .config import REQUIRED_COMPONENT_IDS


def find_app_root(extract_dir: Path) -> Path:
    direct = extract_dir / "config.yaml"
    if direct.exists():
        return extract_dir
    candidates = list(extract_dir.rglob("config.yaml"))
    if len(candidates) == 1:
        return candidates[0].parent
    raise HTTPException(status_code=400, detail="config.yaml not found in zip")


def load_config(app_root: Path) -> dict[str, Any]:
    config_path = app_root / "config.yaml"
    if not config_path.exists():
        raise HTTPException(status_code=400, detail="config.yaml not found in zip")

    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise HTTPException(status_code=400, detail="Invalid config format")
    if "agents" not in config or "tools" not in config or "app" not in config:
        raise HTTPException(status_code=400, detail="Config must include app, agents, tools")
    return config


def build_components(config: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str]:
    components: list[dict[str, Any]] = []
    app_config = config.get("app", {})
    entrypoint_id = app_config.get("entrypoint", "orchestrator")
    entrypoint_path = app_config.get("entrypoint_path", "/orchestrate")

    next_port = 9100

    def take_port() -> int:
        nonlocal next_port
        port = next_port
        next_port += 1
        return port

    orchestrator_base = app_config.get("orchestrator_url", "http://orchestrator")
    orchestrator_host = urlparse(orchestrator_base).hostname or "orchestrator"

    components.append(
        {
            "id": "orchestrator",
            "label": "Orchestrator",
            "port_env": "ORCHESTRATOR_PORT",
            "default_port": take_port(),
            "group": "app",
            "service_name": orchestrator_host,
        }
    )

    agents = config.get("agents", {})
    for key, value in agents.items():
        service_name = urlparse(value).hostname or key
        components.append(
            {
                "id": key,
                "label": f"{key.replace('-', ' ').title()} Agent",
                "port_env": f"{key.replace('-', '_').upper()}_PORT",
                "default_port": take_port(),
                "group": "agents",
                "service_name": service_name,
            }
        )

    tools = config.get("tools", {})
    for key, value in tools.items():
        service_name = urlparse(value).hostname or key
        components.append(
            {
                "id": key,
                "label": f"{key.replace('-', ' ').title()} Tool",
                "port_env": f"{key.replace('-', '_').upper()}_PORT",
                "default_port": take_port(),
                "group": "tools",
                "service_name": service_name,
            }
        )

    component_ids = {item["id"] for item in components}
    missing = REQUIRED_COMPONENT_IDS.difference(component_ids)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required components in config: {', '.join(sorted(missing))}",
        )

    return components, entrypoint_id, entrypoint_path


def validate_ports(ports: dict[str, Any], components: list[dict[str, Any]]) -> dict[str, str]:
    if not isinstance(ports, dict):
        raise HTTPException(status_code=400, detail="Missing ports configuration")
    missing = [item["id"] for item in components if item["id"] not in ports]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing ports: {', '.join(missing)}")
    return {key: str(value) for key, value in ports.items()}
