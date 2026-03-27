from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlparse

from inboxpilot.config_loader import resolve_service_url


def _normalize(name: str) -> str:
    return name.replace("-", "_").upper()


def _port_candidates(component: str, section: str) -> list[str]:
    token = _normalize(component)
    section_token = _normalize(section.rstrip("s"))
    return [
        f"{token}_{section_token}_PORT",
        f"{token}_SERVICE_PORT",
        f"{token}_PORT",
    ]


def resolve_component_url(
    config: dict[str, Any],
    section: str,
    component: str,
    default_port: int | None = None,
) -> str:
    section_data = config.get(section, {})
    if component not in section_data:
        raise KeyError(f"Missing component '{component}' in config section '{section}'")

    base_url = str(section_data[component])
    for env_name in _port_candidates(component, section):
        value = os.getenv(env_name)
        if value:
            try:
                return resolve_service_url(base_url, int(value))
            except ValueError:
                continue

    if default_port is not None:
        return resolve_service_url(base_url, default_port)

    parsed = urlparse(base_url)
    if parsed.port is not None:
        return base_url.rstrip("/")

    raise RuntimeError(
        f"Unable to resolve dynamic port for {section}.{component}; expected env var from platform"
    )
