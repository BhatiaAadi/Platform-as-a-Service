from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


def _reject_hardcoded_port(url: str, location: str) -> None:
    """Raise if *url* contains an explicit port number."""
    from urllib.parse import urlparse

    try:
        if urlparse(url).port is not None:
            raise ValueError(
                f"{location} must not contain a hardcoded port; got {url!r}"
            )
    except ValueError as exc:
        raise ValueError(f"Invalid URL at {location}: {exc}") from exc


def _validate_config(data: dict[str, Any]) -> None:
    if "ports" in data:
        raise ValueError("config.yaml must not include a top-level 'ports' section")

    app_cfg = data.get("app", {})
    orchestrator_url = app_cfg.get("orchestrator_url")
    if isinstance(orchestrator_url, str):
        _reject_hardcoded_port(orchestrator_url, "app.orchestrator_url")

    for section in ("agents", "tools"):
        for name, raw_url in data.get(section, {}).items():
            if isinstance(raw_url, str):
                _reject_hardcoded_port(raw_url, f"{section}.{name}")


def load_config(path: str | None = None) -> dict[str, Any]:
    config_path = Path(path or os.getenv("CONFIG_PATH", "config.yaml"))
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("config.yaml must parse to a YAML mapping")
    _validate_config(data)
    return data
