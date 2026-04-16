from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from fastapi import HTTPException


ENV_REF_PATTERN = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)\}")


def _has_explicit_port(url: str) -> bool:
    parsed = urlparse(url)
    try:
        return parsed.port is not None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid service URL '{url}': {exc}") from exc


def _validate_dynamic_config(config: dict[str, Any]) -> None:
    if "ports" in config:
        raise HTTPException(
            status_code=400,
            detail="config.yaml must not include a top-level 'ports' section",
        )

    app_cfg = config.get("app", {})
    orchestrator_url = app_cfg.get("orchestrator_url")
    if isinstance(orchestrator_url, str) and _has_explicit_port(orchestrator_url):
        raise HTTPException(
            status_code=400,
            detail="app.orchestrator_url must not contain a hardcoded port",
        )

    for section in ("agents", "tools"):
        section_data = config.get(section, {})
        if not isinstance(section_data, dict):
            continue
        for name, raw_url in section_data.items():
            if isinstance(raw_url, str) and _has_explicit_port(raw_url):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"{section}.{name} must not contain a hardcoded port; use host-only URL"
                    ),
                )

    kafka_cfg = config.get("kafka")
    if not isinstance(kafka_cfg, dict):
        raise HTTPException(
            status_code=400,
            detail="Config must include a 'kafka' section for Kafka-based communication",
        )
    required = ("bootstrap_servers", "request_topic", "response_topic", "trace_topic")
    for key in required:
        value = kafka_cfg.get(key)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(status_code=400, detail=f"kafka.{key} is required")

    bootstrap = str(kafka_cfg.get("bootstrap_servers", "")).strip()
    host = bootstrap.rsplit(":", 1)[0] if ":" in bootstrap else bootstrap
    if host in {"localhost", "127.0.0.1"}:
        raise HTTPException(
            status_code=400,
            detail="kafka.bootstrap_servers must use the kafka service host (example: kafka:9092), not localhost",
        )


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
    if "app" not in config:
        raise HTTPException(status_code=400, detail="Config must include an 'app' section")
    _validate_dynamic_config(config)
    return config


def build_components(config: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str]:
    """Build the canonical component list from config.yaml.

    Component metadata is derived from three config sections:
    - agents / tools / app  → which components exist and what their service URLs are
    - components            → how each component is run (command, env, depends_on)
    - components            → process metadata and dependencies

    The platform injects CONFIG_PATH and PORT automatically; everything else
    is passed through from the per-component 'env' block in config.yaml.
    """
    components: list[dict[str, Any]] = []
    app_config = config.get("app", {})
    entrypoint_id = app_config.get("entrypoint", "orchestrator")
    entrypoint_path = app_config.get("entrypoint_path", "/")

    default_entrypoint_port = int(app_config.get("entrypoint_port", 8000))

    component_specs = config.get("components", {})

    # ── Orchestrator ─────────────────────────────────────────────────────────
    orchestrator_base = app_config.get("orchestrator_url", "http://orchestrator")
    orchestrator_host = urlparse(orchestrator_base).hostname or "orchestrator"
    spec = component_specs.get("orchestrator", {})
    components.append(
        {
            "id": "orchestrator",
            "label": "Orchestrator",
            "group": "app",
            "service_name": orchestrator_host,
            "command": spec.get("command", "python -m app.orchestrator"),
            "env": spec.get("env", {}),
            "depends_on": spec.get("depends_on", []),
            "expose_http": entrypoint_id == "orchestrator",
            "default_port": default_entrypoint_port if entrypoint_id == "orchestrator" else None,
        }
    )

    # ── Agents ───────────────────────────────────────────────────────────────
    for key, value in config.get("agents", {}).items():
        service_name = urlparse(str(value)).hostname or key
        spec = component_specs.get(key, {})
        components.append(
            {
                "id": key,
                "label": f"{key.replace('-', ' ').title()} Agent",
                "group": "agents",
                "service_name": service_name,
                "command": spec.get("command", f"python -m app.agents.{key}"),
                "env": spec.get("env", {}),
                "depends_on": spec.get("depends_on", []),
                "expose_http": key == entrypoint_id,
                "default_port": default_entrypoint_port if key == entrypoint_id else None,
            }
        )

    # ── Tools ────────────────────────────────────────────────────────────────
    for key, value in config.get("tools", {}).items():
        service_name = urlparse(str(value)).hostname or key
        spec = component_specs.get(key, {})
        components.append(
            {
                "id": key,
                "label": f"{key.replace('-', ' ').title()} Tool",
                "group": "tools",
                "service_name": service_name,
                "command": spec.get("command", f"python -m app.tools.{key}"),
                "env": spec.get("env", {}),
                "depends_on": spec.get("depends_on", []),
                "expose_http": key == entrypoint_id,
                "default_port": default_entrypoint_port if key == entrypoint_id else None,
            }
        )

    return components, entrypoint_id, entrypoint_path


def validate_ports(ports: dict[str, Any], components: list[dict[str, Any]]) -> dict[str, str]:
    """Resolve only HTTP entrypoint host port. Non-HTTP components do not expose host ports."""

    result: dict[str, str] = {}
    for item in components:
        cid = item["id"]
        if not bool(item.get("expose_http")):
            continue
        default_port = item.get("default_port", 8000)
        if cid in ports:
            try:
                chosen = int(str(ports[cid]))
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid port for {cid}") from exc
            if chosen < 1 or chosen > 65535:
                raise HTTPException(status_code=400, detail=f"Port out of range for {cid}")
            result[cid] = str(chosen)
            continue

        result[cid] = str(int(default_port))
    return result


def collect_required_host_env(config: dict[str, Any]) -> dict[str, list[str]]:
    """Collect host env var references from component env values like ${GROQ_API_KEY}."""
    requirements: dict[str, list[str]] = {}
    components_cfg = config.get("components", {})
    if not isinstance(components_cfg, dict):
        return requirements

    for component_id, spec in components_cfg.items():
        if not isinstance(spec, dict):
            continue
        env_map = spec.get("env", {})
        if not isinstance(env_map, dict):
            continue

        names: set[str] = set()
        for value in env_map.values():
            if not isinstance(value, str):
                continue
            for match in ENV_REF_PATTERN.findall(value):
                names.add(match)
        if names:
            requirements[str(component_id)] = sorted(names)

    return requirements


def validate_required_host_env(config: dict[str, Any]) -> None:
    requirements = collect_required_host_env(config)
    missing: list[str] = []
    for component_id, names in requirements.items():
        for env_name in names:
            if not os.getenv(env_name):
                missing.append(f"{component_id}:{env_name}")

    if missing:
        raise HTTPException(
            status_code=400,
            detail=(
                "Missing required host environment variables referenced in config.yaml: "
                + ", ".join(missing)
            ),
        )
