from __future__ import annotations

import json
import re
import shlex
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

ENV_REF_PATTERN = re.compile(r"\$\{([A-Z_][A-Z0-9_]*)\}")


def _collect_host_env(components: list[dict[str, Any]]) -> set[str]:
    names: set[str] = set()
    for comp in components:
        env_map = comp.get("env", {})
        if not isinstance(env_map, dict):
            continue
        for value in env_map.values():
            if not isinstance(value, str):
                continue
            for match in ENV_REF_PATTERN.findall(value):
                names.add(match)
    return names


def _shell_env_value(value: Any) -> str:
    text = str(value)
    if "${" in text:
        return "\"" + text.replace('"', '\\"') + "\""
    return shlex.quote(text)


def _make_pod_entrypoint(
    components: list[dict[str, Any]],
    ports: dict[str, str],
    entrypoint_id: str,
) -> str:
    """Build a shell entrypoint that starts all component commands in one pod."""
    http_components = [comp for comp in components if bool(comp.get("expose_http"))]
    base_port_raw = ports.get(entrypoint_id, "")
    try:
        base_port = int(base_port_raw) if base_port_raw else 8000
    except (TypeError, ValueError):
        base_port = 8000

    http_ports: dict[str, int] = {}
    for index, comp in enumerate(http_components):
        http_ports[comp["id"]] = base_port + index

    lines = [
        "#!/bin/sh",
        "set -e",
        "PID_DIR=\"/app/.platform/pids\"",
        "mkdir -p \"$PID_DIR\"",
        "POD_COMPONENTS=\"${POD_COMPONENTS:-}\"",
        "pids=\"\"",
    ]

    for comp in components:
        comp_id = str(comp.get("id", "component"))
        env_map: dict[str, Any] = {"CONFIG_PATH": "/app/config.yaml"}
        env_map.update(comp.get("env", {}) if isinstance(comp.get("env"), dict) else {})
        if comp_id in http_ports:
            env_map["PORT"] = str(http_ports[comp_id])

        env_parts = [f"{key}={_shell_env_value(value)}" for key, value in env_map.items()]
        env_blob = " ".join(env_parts)
        raw_cmd = str(comp.get("command", ""))
        cmd = shlex.quote(raw_cmd)
        escaped_exec_cmd = raw_cmd.replace('"', '\\"')
        label = shlex.quote(comp_id)
        lines.append("start_comp=1")
        lines.append("if [ -n \"$POD_COMPONENTS\" ]; then")
        lines.append(f"  case \",${{POD_COMPONENTS}},\" in *\",{comp_id},\"*) ;; *) start_comp=0 ;; esac")
        lines.append("fi")
        lines.append("if [ \"$start_comp\" != \"1\" ]; then")
        lines.append(f"  echo \"skipping {label}\"")
        lines.append("else")
        lines.append(f"echo \"starting {label}\"")
        lines.append(f"env {env_blob} sh -c \"exec {escaped_exec_cmd}\" >/proc/1/fd/1 2>/proc/1/fd/2 &")
        lines.append(f"echo $! >> \"$PID_DIR/{comp_id}.txt\"")
        lines.append("pids=\"$pids $!\"")
        lines.append("fi")

    lines.append("if [ -z \"$pids\" ]; then")
    lines.append("  while true; do sleep 3600; done")
    lines.append("fi")
    lines.append("wait $pids || true")
    lines.append("while true; do sleep 3600; done")
    lines.append("")
    return "\n".join(lines)


def _make_pod_supervisor(
    components: list[dict[str, Any]],
    ports: dict[str, str],
    entrypoint_id: str,
) -> str:
    """Create a simple start/stop helper for scaling inside a pod."""
    http_components = [comp for comp in components if bool(comp.get("expose_http"))]
    base_port_raw = ports.get(entrypoint_id, "")
    try:
        base_port = int(base_port_raw) if base_port_raw else 8000
    except (TypeError, ValueError):
        base_port = 8000

    http_ports: dict[str, int] = {}
    for index, comp in enumerate(http_components):
        http_ports[comp["id"]] = base_port + index

    lines = [
        "#!/bin/sh",
        "set -e",
        "ACTION=\"$1\"",
        "COMP=\"$2\"",
        "PID_DIR=\"/app/.platform/pids\"",
        "mkdir -p \"$PID_DIR\"",
        "case \"$COMP\" in",
    ]

    for comp in components:
        comp_id = str(comp.get("id", "component"))
        env_map: dict[str, Any] = {"CONFIG_PATH": "/app/config.yaml"}
        env_map.update(comp.get("env", {}) if isinstance(comp.get("env"), dict) else {})
        if comp_id in http_ports:
            env_map["PORT"] = str(http_ports[comp_id])
        pid_file = f"$PID_DIR/{comp_id}.txt"
        cmd = str(comp.get("command", "")).strip()
        lines.append(f"  {comp_id})")
        lines.append(f"    PID_FILE=\"{pid_file}\"")
        for key, value in env_map.items():
            lines.append(f"    export {key}={_shell_env_value(value)}")
        escaped_cmd = cmd.replace('"', '\\"')
        lines.append(f'    CMD="{escaped_cmd}"')
        lines.append("    ;;")

    lines.extend(
        [
            "  *)",
            "    echo \"unknown component: $COMP\"",
            "    exit 1",
            "    ;;",
            "esac",
            "case \"$ACTION\" in",
            "  start)",
            "    sh -c \"exec $CMD\" >/proc/1/fd/1 2>/proc/1/fd/2 &",
            "    PID=$!",
            "    echo $PID >> \"$PID_FILE\"",
            "    echo \"started $COMP pid=$PID\"",
            "    ;;",
            "  stop)",
            "    if [ ! -f \"$PID_FILE\" ]; then",
            "      echo \"no pid file for $COMP\"",
            "      exit 0",
            "    fi",
            "    killed=0",
            "    alive=0",
            "    while IFS= read -r PID; do",
            "      PID=$(echo \"$PID\" | tr -d '\\n' || true)",
            "      [ -n \"$PID\" ] || continue",
            "      if ps -p \"$PID\" >/dev/null 2>&1; then",
            "        alive=$((alive+1))",
            "        kill \"$PID\" 2>/dev/null || true",
            "        echo \"stopped $COMP pid=$PID\"",
            "        killed=$((killed+1))",
            "      fi",
            "    done < \"$PID_FILE\"",
            "    : > \"$PID_FILE\"",
            "    if [ \"$alive\" -eq 0 ]; then",
            "      echo \"no live process found for $COMP\"",
            "    fi",
            "    ;;",
            "  *)",
            "    echo \"usage: pod_supervisor.sh <start|stop> <component_id>\"",
            "    exit 1",
            "    ;;",
            "esac",
            "",
        ]
    )

    return "\n".join(lines)


def _assign_components_to_pods(
    components: list[dict[str, Any]],
    pod_count: int,
) -> list[list[str]]:
    pods: list[list[str]] = [[] for _ in range(max(1, pod_count))]
    for comp in components:
        target_index = min(range(len(pods)), key=lambda idx: len(pods[idx]))
        pods[target_index].append(str(comp.get("id", "component")))
    return pods


def compose_service_specs(
    components: list[dict[str, Any]],
    ports: dict[str, str],
    pod_components: list[list[str]],
    pod_count: int = 1,
) -> list[dict[str, Any]]:
    """Build Docker Compose service specs dynamically from the component list.

    Each pod is a cohesive unit containing ALL components grouped together.
    When pod_count > 1, generates N pod services, each running all components
    inside a single container.
    """
    specs = []
    entrypoint_id = next((comp["id"] for comp in components if comp.get("expose_http")), "")
    port = ports.get(entrypoint_id, "") if entrypoint_id else ""
    expose_http = any(bool(comp.get("expose_http")) for comp in components)
    component_service_names = {comp.get("service_name") for comp in components}

    host_env = _collect_host_env(components)
    env: dict[str, str] = {"CONFIG_PATH": "/app/config.yaml"}
    for name in sorted(host_env):
        env[name] = f"${{{name}}}"

    depends_on: list[str] = []
    for comp in components:
        for dep in comp.get("depends_on", []):
            if dep in component_service_names:
                continue
            if dep not in depends_on:
                depends_on.append(dep)

    for pod_idx in range(pod_count):
        service_name = f"pod-{pod_idx + 1}"
        pod_list = pod_components[pod_idx] if pod_idx < len(pod_components) else []
        pod_component_str = ",".join(pod_list)
        pod_env = {
            **env,
            "POD_COMPONENTS": pod_component_str,
            "POD_ID": service_name,
            "LB_URL": "http://lb:8100",
        }
        specs.append(
            {
                "id": service_name,
                "service": service_name,
                "pod_index": pod_idx,
                "command": "/app/.platform/pod_entrypoint.sh",
                "port": port,
                "expose_http": expose_http,
                "env": pod_env,
                "depends_on": depends_on,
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
    lb_command: str = "python -m app.services.lb_service",
) -> str:
    """Render a docker-compose YAML string from component specs.

    If kafka_config is provided (from config.yaml[kafka]), a Kafka service is
    appended automatically so the app's messaging bus is available.

    Only the first pod of an HTTP-exposed service maps to a host port.
    Kafka runs on pod 1 only (if app uses Kafka).
    """
    lines: list[str] = ["services:"]

    lb_enabled = bool(kafka_config) and bool(image_tags.get("pod-1"))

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
        serve_http = spec.get("expose_http")
        port = str(spec.get("port", ""))
        pod_idx = spec.get("pod_index", 0)
        # Only first pod of an HTTP-exposed service maps to a host port
        if serve_http and port and pod_idx == 0:
            lines.append("    ports:")
            lines.append(f"      - \"{port}:{port}\"")
        dependencies = list(spec.get("depends_on", []))
        if lb_enabled and "lb" not in dependencies:
            dependencies.append("lb")
        if kafka_config and "kafka" not in dependencies:
            dependencies.append("kafka")
        if dependencies:
            lines.append("    depends_on:")
            for dep in dependencies:
                lines.append(f"      - {dep}")
        lines.append("")

    if lb_enabled:
        lb_image = image_tags.get("pod-1", "")
        lines.extend(
            [
                "  lb:",
                f"    image: {lb_image}",
                f"    command: {lb_command}",
                "    environment:",
                "      CONFIG_PATH: \"/app/config.yaml\"",
                "      POD_ID: \"lb\"",
                "    depends_on:",
                "      - kafka",
                "",
            ]
        )

    # Append Kafka if the app uses it (only once, on pod 1)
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


def _infer_lb_command(config: dict[str, Any]) -> str:
    entrypoint_id = str(config.get("app", {}).get("entrypoint", "orchestrator"))
    entry_cmd = str(
        config.get("components", {}).get(entrypoint_id, {}).get("command", "")
    ).strip()
    if entry_cmd.startswith("python -m ") and ".services." in entry_cmd:
        module = entry_cmd[len("python -m "):]
        prefix = module.split(".services.", 1)[0].strip()
        if prefix:
            return f"python -m {prefix}.services.lb_service"
    return "python -m app.services.lb_service"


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
        "RUN apt-get update && apt-get install -y --no-install-recommends procps && rm -rf /var/lib/apt/lists/*\n\n"
        "COPY requirements.txt /app/requirements.txt\n"
        "RUN pip install --no-cache-dir -r /app/requirements.txt\n\n"
        "COPY . /app\n"
        "RUN if [ -f /app/.platform/pod_entrypoint.sh ]; then chmod +x /app/.platform/pod_entrypoint.sh; fi\n"
        "RUN if [ -f /app/.platform/pod_supervisor.sh ]; then chmod +x /app/.platform/pod_supervisor.sh; fi\n"
        "EXPOSE 8000\n"
        f"CMD {cmd_json}\n"
    )


def prepare_runtime_files(
    deployment_id: str,
    app_root: Path,
    ports: dict[str, str],
    components: list[dict[str, Any]],
    config: dict[str, Any],
    pod_count: int = 1,
) -> tuple[Path, Path, Path, dict[str, str], list[dict[str, Any]], list[list[str]]]:
    """Generate all runtime artefacts (Dockerfile, compose files) for a deployment.

    Everything is driven by the component list and the raw config — no
    InboxPilot-specific knowledge lives here.
    When pod_count > 1, generates N containers per service for pod-based deployment.
    """
    requirements_path = app_root / "requirements.txt"
    if not requirements_path.exists():
        raise HTTPException(status_code=400, detail="App must include requirements.txt")

    runtime_root = RUNTIME_DIR / deployment_id
    runtime_root.mkdir(parents=True, exist_ok=True)

    entrypoint_id = str(config.get("app", {}).get("entrypoint", "orchestrator"))
    platform_dir = app_root / ".platform"
    platform_dir.mkdir(parents=True, exist_ok=True)
    entrypoint_path = platform_dir / "pod_entrypoint.sh"
    entrypoint_path.write_text(
        _make_pod_entrypoint(components, ports, entrypoint_id),
        encoding="utf-8",
    )
    entrypoint_path.chmod(0o755)

    supervisor_path = platform_dir / "pod_supervisor.sh"
    supervisor_path.write_text(
        _make_pod_supervisor(components, ports, entrypoint_id),
        encoding="utf-8",
    )
    supervisor_path.chmod(0o755)

    dockerfile_content = _make_dockerfile(app_root, config)
    dockerfile_path = runtime_root / "Dockerfile"
    dockerfile_path.write_text(dockerfile_content, encoding="utf-8")

    app_id = config.get("app", {}).get("app_id", deployment_id)
    pod_components = _assign_components_to_pods(components, pod_count)
    specs = compose_service_specs(components, ports, pod_components, pod_count)
    image_tags = {
        spec["service"]: f"{app_id}/{deployment_id}-{spec['service']}:latest"
        for spec in specs
    }

    kafka_config = config.get("kafka")
    lb_command = _infer_lb_command(config)

    build_compose_path = runtime_root / "docker-compose.build.yml"
    deploy_compose_path = runtime_root / "docker-compose.deploy.yml"

    build_compose = render_compose(
        specs,
        image_tags,
        with_build=True,
        app_root=app_root,
        dockerfile_path=dockerfile_path,
        kafka_config=kafka_config,
        lb_command=lb_command,
    )
    deploy_compose = render_compose(
        specs,
        image_tags,
        with_build=False,
        app_root=app_root,
        dockerfile_path=dockerfile_path,
        kafka_config=kafka_config,
        lb_command=lb_command,
    )

    build_compose_path.write_text(build_compose, encoding="utf-8")
    deploy_compose_path.write_text(deploy_compose, encoding="utf-8")

    return runtime_root, build_compose_path, deploy_compose_path, image_tags, specs, pod_components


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
