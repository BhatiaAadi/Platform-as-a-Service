from __future__ import annotations

import json
import os
import subprocess
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse


DATA_DIR = Path(__file__).resolve().parent / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
DEPLOYMENTS_DIR = DATA_DIR / "deployments"
LOGS_DIR = DATA_DIR / "logs"
ACTIVE_FILE = DATA_DIR / "active.json"
CURRENT_FILE = DATA_DIR / "current.json"
STATUS_FILE = DATA_DIR / "status.json"

app = FastAPI(title="InboxPilot Platform")


def _load_active() -> dict[str, Any] | None:
    if not ACTIVE_FILE.exists():
        return None
    return json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))


def _save_active(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _load_current() -> dict[str, Any] | None:
    if not CURRENT_FILE.exists():
        return None
    return json.loads(CURRENT_FILE.read_text(encoding="utf-8"))


def _save_current(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CURRENT_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _clear_current() -> None:
    if CURRENT_FILE.exists():
        CURRENT_FILE.unlink()


def _load_status() -> list[dict[str, Any]]:
    if not STATUS_FILE.exists():
        return []
    return json.loads(STATUS_FILE.read_text(encoding="utf-8"))


def _save_status(items: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_FILE.write_text(json.dumps(items[-200:], indent=2), encoding="utf-8")


def _append_status(step: str, detail: str | None = None) -> None:
    items = _load_status()
    entry: dict[str, Any] = {"step": step}
    if detail:
        entry["detail"] = detail
    items.append(entry)
    _save_status(items)


def _validate_ports(ports: dict[str, Any], components: list[dict[str, Any]]) -> dict[str, str]:
    if not isinstance(ports, dict):
        raise HTTPException(status_code=400, detail="Missing ports configuration")
    missing = [item["id"] for item in components if item["id"] not in ports]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing ports: {', '.join(missing)}")
    return {key: str(value) for key, value in ports.items()}


def _write_env(ports: dict[str, str], components: list[dict[str, Any]], app_root: Path) -> None:
    lines = []
    for item in components:
        env_key = item["port_env"]
        port_value = ports[item["id"]]
        lines.append(f"{env_key}={port_value}")
    (app_root / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _find_app_root(extract_dir: Path) -> Path:
    direct = extract_dir / "docker-compose.yml"
    if direct.exists():
        return extract_dir
    candidates = list(extract_dir.rglob("docker-compose.yml"))
    if len(candidates) == 1:
        return candidates[0].parent
    raise HTTPException(status_code=400, detail="docker-compose.yml not found in zip")


def _load_config(app_root: Path) -> dict[str, Any]:
    config_path = app_root / "config.yaml"
    if not config_path.exists():
        raise HTTPException(status_code=400, detail="config.yaml not found in zip")
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise HTTPException(status_code=400, detail="Invalid config format")
    if "agents" not in config or "tools" not in config or "app" not in config:
        raise HTTPException(status_code=400, detail="Config must include app, agents, tools")
    return config


def _build_components(config: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str]:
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

    return components, entrypoint_id, entrypoint_path


def _run_compose(app_root: Path, project_name: str, args: list[str], log_file: Path) -> str:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with log_file.open("a", encoding="utf-8") as handle:
        command_line = f"$ docker compose --project-name {project_name} {' '.join(args)}"
        handle.write(f"{command_line}\n")
        process = subprocess.Popen(
            ["docker", "compose", "--project-name", project_name] + args,
            cwd=str(app_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        output_lines: list[str] = []
        if process.stdout:
            for line in process.stdout:
                handle.write(line)
                output_lines.append(line)
        return_code = process.wait()

    output = "".join(output_lines).strip()
    if return_code != 0:
        raise HTTPException(status_code=500, detail=output or "Docker compose failed")
    return output


def _compose_ps(project_name: str, app_root: Path) -> dict[str, str]:
    result = subprocess.run(
        ["docker", "compose", "--project-name", project_name, "ps", "--format", "json"],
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


@app.get("/")
async def index() -> FileResponse:
    web_root = Path(__file__).resolve().parent / "web" / "index.html"
    return FileResponse(web_root)


@app.post("/api/inspect")
async def inspect_app(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")

    _append_status("inspect_started", file.filename)

    deployment_id = os.urandom(4).hex()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)

    zip_path = UPLOADS_DIR / f"{deployment_id}.zip"
    content = await file.read()
    zip_path.write_bytes(content)
    _append_status("zip_saved", zip_path.name)

    extract_dir = DEPLOYMENTS_DIR / deployment_id
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(extract_dir)
    _append_status("zip_extracted", deployment_id)

    app_root = _find_app_root(extract_dir)
    config = _load_config(app_root)
    components, entrypoint_id, entrypoint_path = _build_components(config)
    _append_status("config_loaded", app_root.name)
    metadata = {
        "deployment_id": deployment_id,
        "app_root": str(app_root),
        "config": config,
        "components": components,
        "entrypoint_id": entrypoint_id,
        "entrypoint_path": entrypoint_path,
    }
    (extract_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    return {
        "deployment_id": deployment_id,
        "app_id": config.get("app", {}).get("app_id", "unknown"),
        "entrypoint": entrypoint_id,
        "components": components,
    }


@app.post("/api/deploy")
async def deploy(payload: dict[str, Any]) -> dict[str, Any]:
    deployment_id = payload.get("deployment_id")
    if not deployment_id:
        raise HTTPException(status_code=400, detail="deployment_id is required")

    _append_status("deploy_started", deployment_id)

    extract_dir = DEPLOYMENTS_DIR / deployment_id
    if not extract_dir.exists():
        raise HTTPException(status_code=404, detail="Deployment not found")

    app_root = _find_app_root(extract_dir)
    config = _load_config(app_root)
    components, entrypoint_id, entrypoint_path = _build_components(config)

    ports = _validate_ports(payload.get("ports", {}), components)
    _write_env(ports, components, app_root)
    _append_status("env_written", app_root.name)

    active = _load_active()
    if active:
        previous_root = Path(active["app_root"])
        previous_log = Path(active.get("log_file", LOGS_DIR / "previous.log"))
        _append_status("stopping_previous", active["project_name"])
        _run_compose(previous_root, active["project_name"], ["down"], previous_log)

    project_name = f"inboxpilot_{deployment_id}"
    log_file = LOGS_DIR / f"{deployment_id}.log"
    _append_status("compose_up", project_name)
    _append_status("command", f"docker compose --project-name {project_name} up --build -d")
    _save_current(
        {
            "deployment_id": deployment_id,
            "project_name": project_name,
            "log_file": str(log_file),
        }
    )
    try:
        compose_output = _run_compose(app_root, project_name, ["up", "--build", "-d"], log_file)
        if compose_output:
            _append_status("compose_output", compose_output[-400:])
        _append_status("deploy_complete", project_name)
    except HTTPException as exc:
        _append_status("compose_failed", str(exc.detail))
        _append_status("deploy_failed", str(exc.detail))
        raise

    _save_active(
        {
            "deployment_id": deployment_id,
            "project_name": project_name,
            "app_root": str(app_root),
            "entrypoint_id": entrypoint_id,
            "entrypoint_path": entrypoint_path,
            "entrypoint_port": ports[entrypoint_id],
            "log_file": str(log_file),
            "components": components,
            "ports": ports,
        }
    )
    _clear_current()

    state_map = _compose_ps(project_name, app_root)
    deployed_instances = []
    for item in components:
        service_name = item.get("service_name", item["id"])
        host_port = ports[item["id"]]
        deployed_instances.append(
            {
                "id": item["id"],
                "label": item["label"],
                "group": item["group"],
                "service": service_name,
                "host_port": host_port,
                "url": f"http://localhost:{host_port}",
                "status": state_map.get(service_name, "unknown"),
            }
        )

    main_url = f"http://localhost:{ports[entrypoint_id]}"
    orchestrator_url = f"{main_url}{entrypoint_path}"

    _append_status("main_url", main_url)
    _append_status("orchestrator_api", orchestrator_url)

    return {
        "deployment_id": deployment_id,
        "project_name": project_name,
        "output": compose_output,
        "main_url": main_url,
        "orchestrator_api": orchestrator_url,
        "instances": deployed_instances,
    }


@app.get("/api/status")
async def status() -> dict[str, Any]:
    active = _load_active()
    payload: dict[str, Any] = {
        "active": active,
        "current": _load_current(),
        "events": _load_status(),
    }

    if active:
        app_root = Path(active["app_root"])
        project_name = active["project_name"]
        components = active.get("components", [])
        ports = active.get("ports", {})
        state_map = _compose_ps(project_name, app_root)
        instances = []
        for item in components:
            service_name = item.get("service_name", item["id"])
            host_port = ports.get(item["id"], "")
            instances.append(
                {
                    "id": item["id"],
                    "label": item["label"],
                    "group": item["group"],
                    "service": service_name,
                    "host_port": host_port,
                    "url": f"http://localhost:{host_port}" if host_port else "",
                    "status": state_map.get(service_name, "unknown"),
                }
            )
        payload["instances"] = instances
        payload["main_url"] = f"http://localhost:{active['entrypoint_port']}"
        payload["orchestrator_api"] = (
            f"http://localhost:{active['entrypoint_port']}{active['entrypoint_path']}"
        )

    return payload


@app.get("/api/logs")
async def logs() -> dict[str, Any]:
    active = _load_active()
    current = _load_current()
    log_source = active or current
    if not log_source:
        return {"lines": []}
    log_path = Path(log_source.get("log_file", ""))
    if not log_path.exists():
        return {"lines": []}
    lines = log_path.read_text(encoding="utf-8").splitlines()
    return {"lines": lines[-200:]}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
