from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from .config import RUNTIME_DIR


def compose_service_specs(ports: dict[str, str]) -> list[dict[str, Any]]:
    return [
        {
            "id": "orchestrator",
            "service": "orchestrator",
            "command": "python -m inboxpilot.services.orchestrator_service",
            "port": ports["orchestrator"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["orchestrator"],
                "KAFKA_STARTUP_RETRIES": "45",
                "KAFKA_RETRY_DELAY_SECONDS": "2",
                "CLASSIFY_SERVICE_PORT": ports["classify"],
                "FETCH_SERVICE_PORT": ports["fetch"],
                "RESPOND_SERVICE_PORT": ports["respond"],
            },
            "depends_on": ["kafka"],
        },
        {
            "id": "classify",
            "service": "classify-agent",
            "command": "python -m inboxpilot.services.agent_service",
            "port": ports["classify"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["classify"],
                "AGENT_KIND": "classify",
            },
        },
        {
            "id": "fetch",
            "service": "fetch-agent",
            "command": "python -m inboxpilot.services.agent_service",
            "port": ports["fetch"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["fetch"],
                "AGENT_KIND": "fetch",
                "IMAP_TOOL_PORT": ports["imap"],
            },
        },
        {
            "id": "respond",
            "service": "respond-agent",
            "command": "python -m inboxpilot.services.agent_service",
            "port": ports["respond"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["respond"],
                "AGENT_KIND": "respond",
                "CALENDAR_TOOL_PORT": ports["calendar"],
                "DRAFT_TOOL_PORT": ports["draft"],
            },
        },
        {
            "id": "calendar",
            "service": "calendar-tool",
            "command": "python -m inboxpilot.services.tool_service",
            "port": ports["calendar"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["calendar"],
                "TOOL_KIND": "calendar",
            },
        },
        {
            "id": "imap",
            "service": "imap-tool",
            "command": "python -m inboxpilot.services.tool_service",
            "port": ports["imap"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["imap"],
                "TOOL_KIND": "imap",
            },
        },
        {
            "id": "draft",
            "service": "draft-tool",
            "command": "python -m inboxpilot.services.tool_service",
            "port": ports["draft"],
            "env": {
                "CONFIG_PATH": "/app/config.yaml",
                "PORT": ports["draft"],
                "TOOL_KIND": "draft",
            },
        },
    ]


def render_compose(
    specs: list[dict[str, Any]],
    image_tags: dict[str, str],
    with_build: bool,
    app_root: Path,
    dockerfile_path: Path,
) -> str:
    lines: list[str] = ["services:"]
    for spec in specs:
        service = spec["service"]
        lines.append(f"  {service}:")
        lines.append(f"    image: {image_tags[service]}")
        if with_build:
            lines.append("    build:")
            lines.append(f"      context: {app_root}")
            lines.append(f"      dockerfile: {dockerfile_path}")
        lines.append(f"    command: {spec['command']}")
        lines.append("    environment:")
        for key, value in spec["env"].items():
            lines.append(f"      {key}: \"{value}\"")
        lines.append("    ports:")
        lines.append(f"      - \"{spec['port']}:{spec['port']}\"")
        if spec.get("depends_on"):
            lines.append("    depends_on:")
            for dep in spec["depends_on"]:
                lines.append(f"      - {dep}")
        lines.append("")

    lines.extend(
        [
            "  kafka:",
            "    image: apache/kafka:4.0.2",
            "    environment:",
            "      KAFKA_NODE_ID: \"1\"",
            "      KAFKA_PROCESS_ROLES: \"broker,controller\"",
            "      KAFKA_LISTENERS: \"PLAINTEXT://:9092,CONTROLLER://:9093\"",
            "      KAFKA_ADVERTISED_LISTENERS: \"PLAINTEXT://kafka:9092\"",
            "      KAFKA_CONTROLLER_LISTENER_NAMES: \"CONTROLLER\"",
            "      KAFKA_LISTENER_SECURITY_PROTOCOL_MAP: \"CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT\"",
            "      KAFKA_CONTROLLER_QUORUM_VOTERS: \"1@kafka:9093\"",
            "      KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR: \"1\"",
            "      KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR: \"1\"",
            "      KAFKA_TRANSACTION_STATE_LOG_MIN_ISR: \"1\"",
            "      KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS: \"0\"",
            "    ports:",
            "      - \"9092:9092\"",
            "",
        ]
    )
    return "\n".join(lines)


def prepare_runtime_files(
    deployment_id: str,
    app_root: Path,
    ports: dict[str, str],
) -> tuple[Path, Path, Path, dict[str, str], list[dict[str, Any]]]:
    requirements_path = app_root / "requirements.txt"
    if not requirements_path.exists():
        raise HTTPException(status_code=400, detail="App must include requirements.txt")

    runtime_root = RUNTIME_DIR / deployment_id
    runtime_root.mkdir(parents=True, exist_ok=True)

    dockerfile = (
        "FROM python:3.11-slim\n\n"
        "WORKDIR /app\n"
        "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\n\n"
        "COPY requirements.txt /app/requirements.txt\n"
        "RUN pip install --no-cache-dir -r /app/requirements.txt\n\n"
        "COPY . /app\n"
        "EXPOSE 8000\n"
        "CMD [\"python\", \"-m\", \"inboxpilot.services.orchestrator_service\"]\n"
    )
    dockerfile_path = runtime_root / "Dockerfile"
    dockerfile_path.write_text(dockerfile, encoding="utf-8")

    specs = compose_service_specs(ports)
    image_tags = {
        spec["service"]: f"inboxpilot/{deployment_id}-{spec['service']}:latest"
        for spec in specs
    }

    build_compose_path = runtime_root / "docker-compose.build.yml"
    deploy_compose_path = runtime_root / "docker-compose.deploy.yml"

    build_compose = render_compose(
        specs,
        image_tags,
        with_build=True,
        app_root=app_root,
        dockerfile_path=dockerfile_path,
    )
    deploy_compose = render_compose(
        specs,
        image_tags,
        with_build=False,
        app_root=app_root,
        dockerfile_path=dockerfile_path,
    )

    build_compose_path.write_text(build_compose, encoding="utf-8")
    deploy_compose_path.write_text(deploy_compose, encoding="utf-8")

    return runtime_root, build_compose_path, deploy_compose_path, image_tags, specs


def compose_ps(project_name: str, app_root: Path, compose_file: Path) -> dict[str, str]:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            str(compose_file),
            "--project-name",
            project_name,
            "ps",
            "--format",
            "json",
        ],
        cwd=str(app_root),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return {}

    raw = (result.stdout or "").strip()
    if not raw:
        return {}

    status_by_service: dict[str, str] = {}
    try:
        if raw.startswith("["):
            rows = json.loads(raw)
        else:
            rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    except json.JSONDecodeError:
        return {}

    for row in rows:
        service = row.get("Service") or row.get("service") or ""
        state = row.get("State") or row.get("state") or "unknown"
        if service:
            status_by_service[service] = state
    return status_by_service
