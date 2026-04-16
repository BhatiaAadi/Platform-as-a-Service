from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from .config import RUNTIME_DIR


# ─────────────────────────────────────────────────────────────────────────────
# Dynamic spec builder — reads everything from the component list produced by
# inspector.build_components(), which in turn reads config.yaml.
# Nothing here is hardcoded to any specific app.
# ─────────────────────────────────────────────────────────────────────────────

def compose_service_specs(
    components: list[dict[str, Any]],
    ports: dict[str, str],
) -> list[dict[str, Any]]:
    """Build Docker Compose service specs dynamically from the component list.

    Each component carries:
      id           – unique identifier (e.g. "classify", "draft")
      service_name – Docker service / hostname (e.g. "classify-agent")
      command      – entrypoint command read from config.yaml components section
      env          – extra env vars declared in config.yaml components section
      depends_on   – list of service names this service depends on

    The platform automatically injects CONFIG_PATH and PORT so the app code
    never needs to hard-code those values.
    """
    specs = []

    for comp in components:
        cid = comp["id"]
        expose_http = bool(comp.get("expose_http"))
        port = ports.get(cid, "")

        # Start with platform-injected env vars
        env: dict[str, str] = {
            "CONFIG_PATH": "/app/config.yaml",
        }
        if expose_http and port:
            env["PORT"] = str(port)
        # Merge app-declared extra env vars from config.yaml[components][id][env]
        env.update({k: str(v) for k, v in comp.get("env", {}).items()})

        specs.append(
            {
                "id": cid,
                "service": comp["service_name"],
                "command": comp["command"],
                "port": port,
                "expose_http": expose_http,
                "env": env,
                "depends_on": comp.get("depends_on", []),
            }
        )
    return specs


def render_compose(
    specs: list[dict[str, Any]],
    image_tags: dict[str, str],
    with_build: bool,
    app_root: Path,
    dockerfile_path: Path,
    kafka_config: dict[str, Any] | None = None,
) -> str:
    """Render a docker-compose YAML string from component specs.

    If kafka_config is provided (from config.yaml[kafka]), a Kafka service is
    appended automatically so the app's messaging bus is available.
    """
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
        if spec.get("expose_http") and spec.get("port"):
            lines.append("    ports:")
            lines.append(f"      - \"{spec['port']}:{spec['port']}\"")
        dependencies = list(spec.get("depends_on", []))
        if kafka_config and "kafka" not in dependencies:
            dependencies.append("kafka")
        if dependencies:
            lines.append("    depends_on:")
            for dep in dependencies:
                lines.append(f"      - {dep}")
        lines.append("")

    # Append Kafka if the app uses it
    if kafka_config:
        bootstrap = kafka_config.get("bootstrap_servers", "kafka:9092")
        kafka_port = bootstrap.split(":")[-1] if ":" in bootstrap else "9092"
        lines.extend(
            [
                "  kafka:",
                "    image: apache/kafka:4.0.2",
                "    environment:",
                "      KAFKA_NODE_ID: \"1\"",
                "      KAFKA_PROCESS_ROLES: \"broker,controller\"",
                f"      KAFKA_LISTENERS: \"PLAINTEXT://:{kafka_port},CONTROLLER://:9093\"",
                f"      KAFKA_ADVERTISED_LISTENERS: \"PLAINTEXT://kafka:{kafka_port}\"",
                "      KAFKA_CONTROLLER_LISTENER_NAMES: \"CONTROLLER\"",
                "      KAFKA_LISTENER_SECURITY_PROTOCOL_MAP: \"CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT\"",
                "      KAFKA_CONTROLLER_QUORUM_VOTERS: \"1@kafka:9093\"",
                "      KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR: \"1\"",
                "      KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR: \"1\"",
                "      KAFKA_TRANSACTION_STATE_LOG_MIN_ISR: \"1\"",
                "      KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS: \"0\"",
                "",
            ]
        )

    return "\n".join(lines)


def _make_dockerfile(app_root: Path, config: dict[str, Any]) -> str:
    """Generate a Dockerfile from config.yaml.

    Falls back to sensible defaults if the app doesn't declare a custom
    entrypoint or base image in config.
    """
    app_cfg = config.get("app", {})
    base_image = app_cfg.get("base_image", "python:3.11-slim")
    entrypoint_id = app_cfg.get("entrypoint", "orchestrator")

    # Look up the entrypoint command from the components section
    component_cmd = config.get("components", {}).get(entrypoint_id, {}).get(
        "command", f"python -m app.services.{entrypoint_id}"
    )
    cmd_parts = component_cmd.split()
    cmd_json = json.dumps(cmd_parts)

    return (
        f"FROM {base_image}\n\n"
        "WORKDIR /app\n"
        "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\n\n"
        "COPY requirements.txt /app/requirements.txt\n"
        "RUN pip install --no-cache-dir -r /app/requirements.txt\n\n"
        "COPY . /app\n"
        "EXPOSE 8000\n"
        f"CMD {cmd_json}\n"
    )


def prepare_runtime_files(
    deployment_id: str,
    app_root: Path,
    ports: dict[str, str],
    components: list[dict[str, Any]],
    config: dict[str, Any],
) -> tuple[Path, Path, Path, dict[str, str], list[dict[str, Any]]]:
    """Generate all runtime artefacts (Dockerfile, compose files) for a deployment.

    Everything is driven by the component list and the raw config — no
    InboxPilot-specific knowledge lives here.
    """
    requirements_path = app_root / "requirements.txt"
    if not requirements_path.exists():
        raise HTTPException(status_code=400, detail="App must include requirements.txt")

    runtime_root = RUNTIME_DIR / deployment_id
    runtime_root.mkdir(parents=True, exist_ok=True)

    dockerfile_content = _make_dockerfile(app_root, config)
    dockerfile_path = runtime_root / "Dockerfile"
    dockerfile_path.write_text(dockerfile_content, encoding="utf-8")

    app_id = config.get("app", {}).get("app_id", deployment_id)
    specs = compose_service_specs(components, ports)
    image_tags = {
        spec["service"]: f"{app_id}/{deployment_id}-{spec['service']}:latest"
        for spec in specs
    }

    kafka_config = config.get("kafka")

    build_compose_path = runtime_root / "docker-compose.build.yml"
    deploy_compose_path = runtime_root / "docker-compose.deploy.yml"

    build_compose = render_compose(
        specs,
        image_tags,
        with_build=True,
        app_root=app_root,
        dockerfile_path=dockerfile_path,
        kafka_config=kafka_config,
    )
    deploy_compose = render_compose(
        specs,
        image_tags,
        with_build=False,
        app_root=app_root,
        dockerfile_path=dockerfile_path,
        kafka_config=kafka_config,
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


def compose_ps_replica_counts(
    project_name: str,
    app_root: Path,
    compose_file: Path,
) -> dict[str, dict[str, Any]]:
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

    try:
        if raw.startswith("["):
            rows = json.loads(raw)
        else:
            rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    except json.JSONDecodeError:
        return {}

    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        service = row.get("Service") or row.get("service") or ""
        state = str(row.get("State") or row.get("state") or "unknown")
        if not service:
            continue
        bucket = summary.setdefault(service, {"total": 0, "running": 0, "states": []})
        bucket["total"] += 1
        bucket["states"].append(state)
        if state.lower().startswith("running"):
            bucket["running"] += 1

    return summary


def compose_logs(project_name: str, app_root: Path, compose_file: Path, tail: int = 200) -> list[str]:
    result = subprocess.run(
        [
            "docker",
            "compose",
            "-f",
            str(compose_file),
            "--project-name",
            project_name,
            "logs",
            "--no-color",
            "--tail",
            str(max(1, tail)),
        ],
        cwd=str(app_root),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return []
    output = result.stdout or ""
    return output.splitlines()[-tail:]
