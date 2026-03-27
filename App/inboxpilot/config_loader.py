from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import yaml


def _has_explicit_port(url: str) -> bool:
    parsed = urlparse(url)
    try:
        return parsed.port is not None
    except ValueError as exc:
        raise ValueError(f"Invalid service URL '{url}': {exc}") from exc


def _validate_dynamic_config(data: dict[str, Any]) -> None:
    if "ports" in data:
        raise ValueError("config.yaml must not include a top-level 'ports' section")

    app_cfg = data.get("app", {})
    orchestrator_url = app_cfg.get("orchestrator_url")
    if isinstance(orchestrator_url, str) and _has_explicit_port(orchestrator_url):
        raise ValueError("app.orchestrator_url must not contain a hardcoded port")

    for section in ("agents", "tools"):
        section_data = data.get(section, {})
        if not isinstance(section_data, dict):
            continue
        for name, raw_url in section_data.items():
            if isinstance(raw_url, str) and _has_explicit_port(raw_url):
                raise ValueError(
                    f"{section}.{name} must not contain a hardcoded port; use host-only URL"
                )

    secrets_cfg = data.get("secrets", {})
    groq_url = secrets_cfg.get("groq_api_service_url") if isinstance(secrets_cfg, dict) else None
    if isinstance(groq_url, str) and _has_explicit_port(groq_url):
        raise ValueError("secrets.groq_api_service_url must not contain a hardcoded port")


def load_config(path: str | None = None) -> dict[str, Any]:
    config_path = Path(path or os.getenv("CONFIG_PATH", "config.yaml"))
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("config.yaml must parse to a YAML mapping")
    _validate_dynamic_config(data)
    return data


def resolve_service_url(base_url: str, default_port: int) -> str:
    parsed = urlparse(base_url)
    if parsed.port is not None:
        return base_url.rstrip("/")

    netloc = parsed.netloc
    if not netloc:
        netloc = parsed.path
        parsed = parsed._replace(path="")

    netloc = f"{netloc}:{default_port}"
    return urlunparse(parsed._replace(netloc=netloc)).rstrip("/")
