from __future__ import annotations

import json
import os
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi import Request, Response
from fastapi.responses import FileResponse

from platform_core.commands import run_cmd, run_compose
from platform_core.config import DEPLOYMENTS_DIR, LOGS_DIR, UPLOADS_DIR
from platform_core.inspector import (
    build_components,
    collect_required_host_env,
    find_app_root,
    load_config,
    validate_ports,
    validate_required_host_env,
)
from platform_core.lifecycle import MasterLifecycleManager, RequestDispatcher
from platform_core.repository import (
    load_build_artifact,
    list_build_artifacts,
    materialize_deploy_compose,
    restore_images_from_artifact,
    store_build_artifact,
)
from platform_core.runtime import compose_logs, compose_ps, prepare_runtime_files
from platform_core.state_store import (
    append_status,
    clear_current,
    load_active,
    load_current,
    load_status,
    save_active,
    save_current,
)

app = FastAPI(title="Agentic App Platform")
app.state.dispatcher = RequestDispatcher()


def _safe_project_token(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in value.lower())
    compact = "-".join(part for part in cleaned.split("-") if part)
    return compact or "app"


def _platform_base_url() -> str:
    port = int(os.getenv("PORT", "8080"))
    return f"http://localhost:{port}"


def _count_component_instances(pod_assignments: list[dict[str, Any]], component_id: str) -> int:
    return sum(
        1
        for pod in pod_assignments
        for svc in pod.get("services", [])
        if svc.get("component_id") == component_id
    )


def _runtime_pid_count(
    runtime_root: Path,
    project_name: str,
    compose_file: Path,
    service_name: str,
    component_id: str,
) -> int:
    script = (
        f'PID_FILE="/app/.platform/pids/{component_id}.txt"; '
        'if [ ! -f "$PID_FILE" ]; then echo 0; exit 0; fi; '
        'c=0; '
        'while IFS= read -r p; do '
        '  [ -n "$p" ] || continue; '
        '  if kill -0 "$p" 2>/dev/null; then c=$((c+1)); fi; '
        'done < "$PID_FILE"; '
        'echo "$c"'
    )
    try:
        out = run_compose(
            runtime_root,
            project_name,
            ["exec", "-T", service_name, "sh", "-lc", script],
            LOGS_DIR / "status_runtime_probe.log",
            compose_file,
        ).strip()
    except HTTPException:
        return 0
    try:
        return max(0, int(out.splitlines()[-1].strip()))
    except (TypeError, ValueError, IndexError):
        return 0


def _sync_assignments_with_runtime(
    runtime_root: Path,
    project_name: str,
    compose_file: Path,
    components: list[dict[str, Any]],
    pod_assignments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    component_ids = [str(item.get("id", "")).strip() for item in components]
    component_ids = [item for item in component_ids if item]
    if not pod_assignments or not component_ids:
        return pod_assignments

    for pod in pod_assignments:
        pod_index = int(pod.get("index", 0))
        service_name = f"pod-{pod_index + 1}"
        services = list(pod.get("services", []))
        rebuilt: list[dict[str, Any]] = []
        for component_id in component_ids:
            runtime_count = _runtime_pid_count(
                runtime_root=runtime_root,
                project_name=project_name,
                compose_file=compose_file,
                service_name=service_name,
                component_id=component_id,
            )
            if runtime_count <= 0:
                continue
            for _ in range(runtime_count):
                rebuilt.append(
                    {
                        "component_id": component_id,
                        "service_name": service_name,
                        "pod_index": pod_index,
                        "status": "running",
                    }
                )

        if rebuilt:
            pod["services"] = rebuilt
        else:
            pod["services"] = services

    return pod_assignments


def _read_lb_metrics(
    runtime_root: Path,
    project_name: str,
    compose_file: Path,
    log_file: Path,
) -> dict[str, Any]:
    script = (
        "import urllib.request\n"
        "resp=urllib.request.urlopen('http://127.0.0.1:8100/metrics', timeout=4)\n"
        "print(resp.read().decode('utf-8'))\n"
    )
    try:
        out = run_compose(
            runtime_root,
            project_name,
            ["exec", "-T", "lb", "python", "-c", script],
            log_file,
            compose_file,
        ).strip()
    except HTTPException:
        return {"ok": False, "instances": [], "detail": "lb_unavailable"}
    try:
        return json.loads(out.splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return {"ok": False, "instances": [], "detail": "lb_metrics_parse_error"}


def _ensure_pod_service_running(
    runtime_root: Path,
    project_name: str,
    compose_file: Path,
    log_file: Path,
    service_name: str,
) -> None:
    run_compose(
        runtime_root,
        project_name,
        ["up", "-d", service_name],
        log_file,
        compose_file,
    )


@app.get("/")
async def index() -> FileResponse:
    web_root = Path(__file__).resolve().parent / "web" / "index.html"
    return FileResponse(web_root)


@app.get("/style.css")
async def style_css() -> FileResponse:
    web_root = Path(__file__).resolve().parent / "web" / "style.css"
    return FileResponse(web_root, media_type="text/css")


@app.get("/script.js")
async def script_js() -> FileResponse:
    web_root = Path(__file__).resolve().parent / "web" / "script.js"
    return FileResponse(web_root, media_type="application/javascript")


@app.post("/api/inspect")
async def inspect_app(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")

    append_status("inspect_started", file.filename)

    deployment_id = os.urandom(4).hex()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)

    zip_path = UPLOADS_DIR / f"{deployment_id}.zip"
    content = await file.read()
    zip_path.write_bytes(content)
    append_status("zip_saved", zip_path.name)

    extract_dir = DEPLOYMENTS_DIR / deployment_id
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(extract_dir)
    append_status("zip_extracted", deployment_id)

    app_root = find_app_root(extract_dir)
    config = load_config(app_root)
    components, entrypoint_id, entrypoint_path = build_components(config)
    required_host_env = collect_required_host_env(config)
    app_id = str(config.get("app", {}).get("app_id", "app"))
    append_status("config_loaded", app_root.name)
    metadata = {
        "deployment_id": deployment_id,
        "app_root": str(app_root),
        "app_id": app_id,
        "config": config,
        "components": components,
        "entrypoint_id": entrypoint_id,
        "entrypoint_path": entrypoint_path,
    }
    (extract_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    return {
        "deployment_id": deployment_id,
        "app_id": app_id,
        "entrypoint": entrypoint_id,
        "components": components,
        "required_host_env": required_host_env,
    }


@app.post("/api/build")
async def build(payload: dict[str, Any]) -> dict[str, Any]:
    deployment_id = payload.get("deployment_id")
    if not deployment_id:
        raise HTTPException(status_code=400, detail="deployment_id is required")

    append_status("build_started", deployment_id)

    extract_dir = DEPLOYMENTS_DIR / deployment_id
    if not extract_dir.exists():
        raise HTTPException(status_code=404, detail="Deployment not found")

    app_root = find_app_root(extract_dir)
    config = load_config(app_root)
    validate_required_host_env(config)
    app_id = _safe_project_token(str(config.get("app", {}).get("app_id", "app")))
    components, entrypoint_id, entrypoint_path = build_components(config)
    requested_ports = payload.get("ports", {})
    if not isinstance(requested_ports, dict):
        raise HTTPException(status_code=400, detail="ports must be an object when provided")
    ports = validate_ports(requested_ports, components)

    pod_count = payload.get("pod_count", 1)
    try:
        pod_count = int(pod_count)
    except (TypeError, ValueError):
        pod_count = 1
    if pod_count < 1:
        pod_count = 1

    runtime_root, build_compose, deploy_compose, image_tags, specs, pod_components = prepare_runtime_files(
        deployment_id,
        app_root,
        ports,
        components,
        config,
        pod_count,
    )

    build_id = os.urandom(6).hex()
    project_name = f"{app_id}-build-{build_id[:8]}"
    log_file = LOGS_DIR / f"build_{build_id}.log"

    save_current({"phase": "build", "build_id": build_id, "log_file": str(log_file)})
    append_status("runtime_generated", str(runtime_root))
    append_status(
        "build_command",
        f"docker compose -f {build_compose} --project-name {project_name} build",
    )

    run_cmd(
        ["docker", "compose", "-f", str(build_compose), "--project-name", project_name, "build"],
        cwd=runtime_root,
        log_file=log_file,
    )
    append_status("build_images_complete", build_id)

    store_build_artifact(
        build_id=build_id,
        deployment_id=deployment_id,
        app_id=app_id,
        entrypoint_id=entrypoint_id,
        entrypoint_path=entrypoint_path,
        components=components,
        ports=ports,
        pod_components=pod_components,
        image_tags=image_tags,
        deploy_compose=deploy_compose.read_text(encoding="utf-8"),
        log_file=log_file,
        append_status=append_status,
    )

    clear_current()
    append_status("build_complete", build_id)

    return {
        "build_id": build_id,
        "deployment_id": deployment_id,
        "image_count": len(specs),
        "ports": ports,
    }


@app.post("/api/deploy")
async def deploy(payload: dict[str, Any]) -> dict[str, Any]:
    artifact = load_build_artifact(
        build_id=payload.get("build_id"),
        deployment_id=payload.get("deployment_id"),
    )
    build_id = artifact["build_id"]
    app_id = _safe_project_token(str(artifact.get("app_id", "app")))
    append_status("deploy_started", build_id)

    runtime_root, compose_file = materialize_deploy_compose(build_id, artifact["compose_deploy"])
    project_name = f"{app_id}-{build_id[:8]}"
    log_file = LOGS_DIR / f"deploy_{build_id}.log"
    save_current({"phase": "deploy", "build_id": build_id, "log_file": str(log_file)})

    active = load_active()
    if active:
        previous_root = Path(active["runtime_root"])
        previous_compose = Path(
            active.get("compose_file", str(previous_root / "docker-compose.deploy.yml"))
        )
        previous_log = Path(active.get("log_file", LOGS_DIR / "previous.log"))
        append_status("stopping_previous", active["project_name"])
        run_compose(previous_root, active["project_name"], ["down"], previous_log, previous_compose)

    restore_images_from_artifact(artifact, log_file, append_status)

    lifecycle = MasterLifecycleManager(append_status=append_status)
    pod_count = payload.get("pod_count", 1)
    try:
        pod_count = int(pod_count)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="pod_count must be an integer") from exc
    if pod_count < 1:
        raise HTTPException(status_code=400, detail="pod_count must be >= 1")

    append_status(
        "master_system_start",
        f"project={project_name} pod_count={pod_count}",
    )
    lifecycle_result = lifecycle.bootstrap(
        artifact=artifact,
        runtime_root=runtime_root,
        project_name=project_name,
        compose_file=compose_file,
        log_file=log_file,
        pod_count=pod_count,
    )

    components = artifact["components"]
    ports = artifact["ports"]
    entrypoint_id = artifact["entrypoint_id"]
    entrypoint_path = artifact["entrypoint_path"]
    entrypoint_port_raw = ports.get(entrypoint_id)
    if not entrypoint_port_raw:
        raise HTTPException(status_code=400, detail="Entrypoint must expose HTTP with a host port")
    try:
        entrypoint_port = int(entrypoint_port_raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Entrypoint host port must be an integer") from exc

    normalized_entrypoint_path = str(entrypoint_path)
    if not normalized_entrypoint_path.startswith("/"):
        normalized_entrypoint_path = f"/{normalized_entrypoint_path}"

    # Host port is only exposed for pod 1; keep dispatcher on that entrypoint.
    backends = [f"http://localhost:{entrypoint_port}"]
    dispatcher_root = f"{_platform_base_url()}/api/dispatch"
    dispatcher_entrypoint = f"{dispatcher_root}{normalized_entrypoint_path}"

    save_active(
        {
            "build_id": build_id,
            "app_id": app_id,
            "project_name": project_name,
            "runtime_root": str(runtime_root),
            "compose_file": str(compose_file),
            "entrypoint_id": entrypoint_id,
            "entrypoint_path": normalized_entrypoint_path,
            "entrypoint_port": entrypoint_port,
            "pod_assignments": lifecycle_result.get("pod_assignments", []),
            "app_lifecycle": lifecycle_result.get("app_state", {}),
            "dispatcher": {
                "strategy": "round_robin",
                "backends": backends,
                "root": dispatcher_root,
                "entrypoint": dispatcher_entrypoint,
            },
            "log_file": str(log_file),
            "components": components,
            "ports": ports,
        }
    )
    clear_current()

    state_map = compose_ps(project_name, runtime_root, compose_file)
    pod_service_name = "pod-1"
    deployed_instances = []
    pod_assignments = lifecycle_result.get("pod_assignments", [])
    for item in components:
        service_name = pod_service_name
        host_port = ports.get(item["id"], "")
        expose_http = bool(item.get("expose_http"))
        instance_count = _count_component_instances(pod_assignments, item["id"])
        deployed_instances.append(
            {
                "id": item["id"],
                "label": item["label"],
                "group": item["group"],
                "service": service_name,
                "host_port": host_port,
                "url": f"http://localhost:{host_port}" if expose_http and host_port else "",
                "status": state_map.get(service_name, "unknown"),
                "replicas": instance_count,
                "running_replicas": instance_count,
            }
        )

    main_url = dispatcher_root
    orchestrator_url = dispatcher_entrypoint

    append_status("main_url", main_url)
    append_status("orchestrator_api", orchestrator_url)
    append_status("deploy_complete", build_id)

    return {
        "build_id": build_id,
        "app_id": app_id,
        "project_name": project_name,
        "main_url": main_url,
        "orchestrator_api": orchestrator_url,
        "pod_assignments": lifecycle_result.get("pod_assignments", []),
        "instances": deployed_instances,
    }


@app.get("/api/status")
async def status() -> dict[str, Any]:
    active = load_active()
    payload: dict[str, Any] = {
        "active": active,
        "current": load_current(),
        "events": load_status(),
    }

    if active:
        runtime_root = Path(active["runtime_root"])
        compose_file = Path(
            active.get("compose_file", str(runtime_root / "docker-compose.deploy.yml"))
        )
        project_name = active["project_name"]
        components = active.get("components", [])
        ports = active.get("ports", {})
        state_map = compose_ps(project_name, runtime_root, compose_file)
        pod_service_name = "pod-1"
        instances = []
        pod_assignments = _sync_assignments_with_runtime(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            components=components,
            pod_assignments=active.get("pod_assignments", []),
        )
        save_active({**active, "pod_assignments": pod_assignments})
        for item in components:
            service_name = pod_service_name
            host_port = ports.get(item["id"], "")
            expose_http = bool(item.get("expose_http"))
            instance_count = _count_component_instances(pod_assignments, item["id"])
            instances.append(
                {
                    "id": item["id"],
                    "label": item["label"],
                    "group": item["group"],
                    "service": service_name,
                    "host_port": host_port,
                    "url": f"http://localhost:{host_port}" if expose_http and host_port else "",
                    "status": state_map.get(service_name, "unknown"),
                    "replicas": instance_count,
                    "running_replicas": instance_count,
                }
            )
        payload["instances"] = instances
        dispatcher = active.get("dispatcher", {}) if isinstance(active, dict) else {}
        payload["main_url"] = dispatcher.get("root") or f"http://localhost:{active['entrypoint_port']}"
        payload["orchestrator_api"] = (
            dispatcher.get("entrypoint")
            or f"http://localhost:{active['entrypoint_port']}{active['entrypoint_path']}"
        )
        pod_assignments = active.get("pod_assignments", [])
        for pod in pod_assignments:
            service_name = str(pod.get("services", [{}])[0].get("service_name", ""))
            if not service_name:
                service_name = f"pod-{int(pod.get('index', 0)) + 1}"
            status = state_map.get(service_name, "unknown")
            for svc in pod.get("services", []):
                svc["status"] = status
        payload["pod_assignments"] = pod_assignments
        payload["app_lifecycle"] = active.get("app_lifecycle", {})
        payload["lb_metrics"] = _read_lb_metrics(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            log_file=Path(active.get("log_file", LOGS_DIR / "lb_metrics.log")),
        )

    return payload


@app.get("/api/logs")
async def logs() -> dict[str, Any]:
    active = load_active()
    current = load_current()
    lines: list[str] = []

    log_source = current or active
    if log_source:
        log_path = Path(log_source.get("log_file", ""))
        if log_path.exists():
            lines.extend(log_path.read_text(encoding="utf-8").splitlines()[-120:])

    if active:
        runtime_root = Path(active["runtime_root"])
        compose_file = Path(active.get("compose_file", str(runtime_root / "docker-compose.deploy.yml")))
        runtime_lines = compose_logs(active["project_name"], runtime_root, compose_file, tail=200)
        lines.extend(runtime_lines)

    return {"lines": lines[-300:]}


@app.api_route(
    "/api/dispatch",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
)
@app.api_route(
    "/api/dispatch/{target_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
)
async def dispatch(request: Request, target_path: str = "") -> Response:
    active = load_active()
    if not active:
        raise HTTPException(status_code=400, detail="No active deployment")

    dispatcher_cfg = active.get("dispatcher", {})
    backends = dispatcher_cfg.get("backends", [])
    if not isinstance(backends, list) or not backends:
        backends = [f"http://localhost:{active['entrypoint_port']}"]

    deployment_key = str(active.get("build_id", active.get("project_name", "active")))
    backend = app.state.dispatcher.pick_backend(deployment_key, [str(item) for item in backends])

    target = target_path.lstrip("/")
    if not target:
        entrypoint = str(active.get("entrypoint_path", "/")).lstrip("/")
        target = entrypoint
    url = f"{backend.rstrip('/')}/{target}"
    if request.query_params:
        url = f"{url}?{urlencode(list(request.query_params.multi_items()))}"

    body = await request.body()
    excluded_headers = {
        "host",
        "content-length",
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
    outbound_headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in excluded_headers
    }

    timeout = httpx.Timeout(60.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            upstream = await client.request(
                method=request.method,
                url=url,
                content=body,
                headers=outbound_headers,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Dispatcher upstream error: {exc}") from exc

    response_headers = {
        key: value
        for key, value in upstream.headers.items()
        if key.lower() not in excluded_headers
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=response_headers,
        media_type=upstream.headers.get("content-type"),
    )


@app.get("/api/deployments")
async def deployments() -> dict[str, Any]:
    active = load_active()
    items = list_build_artifacts(limit=100)
    active_build = str(active.get("build_id", "")) if active else ""
    return {
        "deployments": [
            {
                **item,
                "active": item.get("build_id", "") == active_build,
            }
            for item in items
        ]
    }


@app.get("/api/deployments/{build_id}")
async def deployment_details(build_id: str) -> dict[str, Any]:
    artifact = load_build_artifact(build_id=build_id, deployment_id=None)
    active = load_active()
    is_active = bool(active and str(active.get("build_id", "")) == str(artifact.get("build_id", "")))
    return {
        "build_id": str(artifact.get("build_id", "")),
        "deployment_id": str(artifact.get("deployment_id", "")),
        "app_id": str(artifact.get("app_id", "app")),
        "entrypoint_id": str(artifact.get("entrypoint_id", "orchestrator")),
        "entrypoint_path": str(artifact.get("entrypoint_path", "/")),
        "components": list(artifact.get("components", [])),
        "ports": dict(artifact.get("ports", {})),
        "active": is_active,
    }


@app.post("/api/scale")
async def scale(payload: dict[str, Any]) -> dict[str, Any]:
    active = load_active()
    if not active:
        raise HTTPException(status_code=400, detail="No active deployment to scale")

    runtime_root = Path(active["runtime_root"])
    compose_file = Path(active.get("compose_file", str(runtime_root / "docker-compose.deploy.yml")))
    project_name = active["project_name"]
    log_file = Path(active.get("log_file", LOGS_DIR / "scale.log"))

    component_id = str(payload.get("component_id", "")).strip()
    if not component_id:
        raise HTTPException(status_code=400, detail="component_id is required")

    replicas_raw = payload.get("replicas")
    try:
        replicas = int(replicas_raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="replicas must be an integer") from exc
    if replicas < 0:
        raise HTTPException(status_code=400, detail="replicas must be >= 0")

    components = active.get("components", [])
    component = next((item for item in components if item.get("id") == component_id), None)
    if not component:
        raise HTTPException(status_code=404, detail=f"Unknown component_id: {component_id}")
    if bool(component.get("expose_http")):
        raise HTTPException(
            status_code=400,
            detail="HTTP-exposed components cannot be scaled inside a pod",
        )

    pod_assignments = active.get("pod_assignments", [])
    if not pod_assignments:
        raise HTTPException(status_code=400, detail="No pod assignments available")

    def current_count() -> int:
        return sum(
            1
            for pod in pod_assignments
            for svc in pod.get("services", [])
            if svc.get("component_id") == component_id
        )

    desired = replicas
    existing = current_count()


    scale_events: list[dict[str, Any]] = []
    while existing < desired:
        target_pod = min(
            pod_assignments,
            key=lambda pod: (len(pod.get("services", [])), int(pod.get("index", 0))),
        )
        pod_index = int(target_pod.get("index", 0))
        service_name = f"pod-{pod_index + 1}"
        _ensure_pod_service_running(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            log_file=log_file,
            service_name=service_name,
        )
        run_compose(
            runtime_root,
            project_name,
            ["exec", "-T", service_name, "sh", "/app/.platform/pod_supervisor.sh", "start", component_id],
            log_file,
            compose_file,
        )

        target_pod.setdefault("services", []).append(
            {
                "component_id": component_id,
                "service_name": service_name,
                "pod_index": pod_index,
                "status": "running",
            }
        )
        scale_events.append({"action": "start", "pod": service_name})
        existing += 1

    while existing > desired:
        target_pod = max(
            pod_assignments,
            key=lambda pod: (
                sum(1 for svc in pod.get("services", []) if svc.get("component_id") == component_id),
                -int(pod.get("index", 0)),
            ),
        )
        pod_index = int(target_pod.get("index", 0))
        service_name = f"pod-{pod_index + 1}"
        count_in_pod = sum(
            1 for svc in target_pod.get("services", []) if svc.get("component_id") == component_id
        )
        if count_in_pod == 0:
            break

        _ensure_pod_service_running(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            log_file=log_file,
            service_name=service_name,
        )
        run_compose(
            runtime_root,
            project_name,
            ["exec", "-T", service_name, "sh", "/app/.platform/pod_supervisor.sh", "stop", component_id],
            log_file,
            compose_file,
        )

        for index in range(len(target_pod.get("services", [])) - 1, -1, -1):
            if target_pod["services"][index].get("component_id") == component_id:
                target_pod["services"].pop(index)
                break

        scale_events.append({"action": "stop", "pod": service_name})
        existing -= 1

    save_active({
        **active,
        "pod_assignments": _sync_assignments_with_runtime(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            components=components,
            pod_assignments=pod_assignments,
        ),
    })

    return {
        "component_id": component_id,
        "replicas": desired,
        "events": scale_events,
    }


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
