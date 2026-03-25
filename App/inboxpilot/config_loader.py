from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import yaml


def load_config(path: str | None = None) -> dict[str, Any]:
    config_path = Path(path or os.getenv("CONFIG_PATH", "config.yaml"))
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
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
