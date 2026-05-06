from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

try:
    from .observability.telemetry_hub import read_telemetry
    from .status_store import append_status, load_status
except ImportError:  # pragma: no cover - script execution fallback
    from observability.telemetry_hub import read_telemetry
    from status_store import append_status, load_status

try:
    from .master_node import MasterNode
except ImportError:  # pragma: no cover - script execution fallback
    from master_node import MasterNode


DATA_DIR = Path(__file__).resolve().parent / "data" / "api"
UPLOADS_DIR = DATA_DIR / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

MASTER = MasterNode(
    worker_count=int(os.getenv("PLATFORM_WORKERS", "5")),
    data_dir=Path(__file__).resolve().parent / "data" / "runtime",
)

app = FastAPI(title="Agentic App Platform")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.state.uploads = {}
app.state.builds = {}
app.state.active_tenant = ""


def _platform_base_url() -> str:
    port = int(os.getenv("PORT", "8080"))
    return f"http://localhost:{port}"


def _generate_id() -> str:
    return os.urandom(6).hex()


def _component_rows(summary: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in summary.get("components", []):
        rows.append(
            {
                "id": item["component_id"],
                "label": item["component_id"].replace("-", " ").title(),
                "group": item["kind"],
                "service_name": item["component_id"],
                "class_path": item["class_path"],
                "instances": None,
                "instances_set_at_deploy": True,
                "expose_http": bool(item.get("expose_http")),
            }
        )
    return rows


def _deployment_instances(deployment: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": component_id,
            "label": component_id.replace("-", " ").title(),
            "group": "component",
            "service": component_id,
            "host_port": "",
            "url": "",
            "status": "running" if replicas > 0 else "stopped",
            "replicas": replicas,
            "running_replicas": replicas,
        }
        for component_id, replicas in sorted(deployment.get("instances", {}).items())
    ]


def _telemetry_lines(tenant_id: str | None = None, limit: int = 200) -> list[str]:
    events = read_telemetry(tenant_id=tenant_id, limit=limit)
    lines = []
    for item in events:
        lines.append(
            f"{item.get('timestamp', '')} [{item.get('component_type', '')}] "
            f"tenant={item.get('tenant_id', '')} node={item.get('node_id', '')} "
            f"service={item.get('service', '')} status={item.get('status', '')} "
            f"message={item.get('message', '')}"
        )
    return lines


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(Path(__file__).resolve().parent / "web" / "index.html")


@app.get("/style.css")
async def style_css() -> FileResponse:
    return FileResponse(Path(__file__).resolve().parent / "web" / "style.css", media_type="text/css")


@app.get("/script.js")
async def script_js() -> FileResponse:
    return FileResponse(
        Path(__file__).resolve().parent / "web" / "script.js",
        media_type="application/javascript",
    )


TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "demos" / "empty_app_template"


@app.get("/api/template")
async def download_template() -> StreamingResponse:
    """Zip the demos/empty_app_template directory and stream it as a download."""
    if not TEMPLATE_DIR.is_dir():
        raise HTTPException(status_code=404, detail="Template directory not found")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(TEMPLATE_DIR.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            if path.name == "README.md":
                continue
            zf.write(path, path.relative_to(TEMPLATE_DIR))
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=app-template.zip"},
    )


@app.post("/api/inspect")
async def inspect_app(file: UploadFile = File(...)) -> dict[str, Any]:
    if not file.filename or not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")

    deployment_id = _generate_id()
    artifact_path = UPLOADS_DIR / f"{deployment_id}.zip"
    artifact_path.write_bytes(await file.read())
    summary = MASTER.inspect_artifact(artifact_path)
    app.state.uploads[deployment_id] = {"artifact_path": artifact_path, "summary": summary}
    append_status("inspect_complete", deployment_id)
    return {
        "deployment_id": deployment_id,
        "app_id": summary["app_id"],
        "entrypoint": summary["entrypoint"],
        "components": _component_rows(summary),
        "required_host_env": {},
    }


@app.post("/api/build")
async def build(payload: dict[str, Any]) -> dict[str, Any]:
    deployment_id = str(payload.get("deployment_id", "")).strip()
    inspection = app.state.uploads.get(deployment_id)
    if not inspection:
        raise HTTPException(status_code=404, detail="Unknown deployment_id")

    artifact = MASTER.build_artifact(inspection["artifact_path"])
    app.state.builds[artifact.build_id] = artifact
    append_status("build_complete", artifact.build_id)
    return {
        "build_id": artifact.build_id,
        "deployment_id": deployment_id,
        "image_count": len(artifact.config_summary.get("components", [])),
        "ports": {},
    }


@app.post("/api/deploy")
async def deploy(payload: dict[str, Any]) -> dict[str, Any]:
    build_id = str(payload.get("build_id", "")).strip()
    if not build_id:
        raise HTTPException(status_code=400, detail="build_id is required")
    tenant_id = str(payload.get("tenant_id", "")).strip() or f"tenant-{_generate_id()[:6]}"

    raw_instances = payload.get("instances", {})
    if raw_instances is None:
        raw_instances = {}
    if not isinstance(raw_instances, dict):
        raise HTTPException(status_code=400, detail="instances must be a mapping when provided")

    deployment = await MASTER.deploy(build_id=build_id, tenant_id=tenant_id, instances=raw_instances)
    app.state.active_tenant = tenant_id
    append_status("deploy_complete", tenant_id)

    orchestrator_api = f"{_platform_base_url()}/api/tenants/{tenant_id}/orchestrate"
    return {
        "build_id": build_id,
        "app_id": deployment["app_id"],
        "project_name": tenant_id,
        "main_url": orchestrator_api,
        "orchestrator_api": orchestrator_api,
        "pod_assignments": deployment["placements"],
        "instances": _deployment_instances(deployment),
    }


@app.get("/api/status")
async def status() -> dict[str, Any]:
    active_tenant = str(app.state.active_tenant or "").strip()
    active_deployment = MASTER.status(active_tenant if active_tenant else None)
    deployment = active_deployment["deployments"].get(active_tenant) if active_tenant else None

    payload: dict[str, Any] = {
        "active": deployment,
        "current": None,
        "events": load_status(),
        "workers": active_deployment["workers"],
        "containers": active_deployment.get("containers", []),
        "docker_available": active_deployment.get("docker_available", False),
    }
    if deployment:
        payload["instances"] = _deployment_instances(deployment)
        payload["main_url"] = f"{_platform_base_url()}/api/tenants/{active_tenant}/orchestrate"
        payload["orchestrator_api"] = payload["main_url"]
        payload["pod_assignments"] = deployment["placements"]
        payload["lb_metrics"] = {
            "ok": True,
            "instances": [
                {
                    "target": "agent.classify",
                    "instance_id": service.get("component_id", ""),
                    "pod_id": pod.get("node_id", ""),
                }
                for pod in deployment["placements"]
                for service in pod.get("services", [])
            ],
        }
    return payload


@app.get("/api/logs")
async def logs() -> dict[str, Any]:
    active_tenant = str(app.state.active_tenant or "").strip() or None
    return {"lines": _telemetry_lines(active_tenant)}


@app.get("/api/deployments")
async def deployments() -> dict[str, Any]:
    items = []
    active_tenant = str(app.state.active_tenant or "").strip()
    for deployment in MASTER.list_deployments():
        items.append(
            {
                "build_id": deployment["build_id"],
                "deployment_id": deployment["tenant_id"],
                "app_id": deployment["app_id"],
                "created_at": None,
                "active": deployment["tenant_id"] == active_tenant,
            }
        )
    return {"deployments": items}


@app.get("/api/deployments/{build_id}")
async def deployment_details(build_id: str) -> dict[str, Any]:
    artifact = app.state.builds.get(build_id)
    if artifact is None:
        raise HTTPException(status_code=404, detail="Unknown build_id")
    summary = artifact.config_summary
    return {
        "build_id": artifact.build_id,
        "deployment_id": "",
        "app_id": artifact.app_id,
        "entrypoint_id": summary["entrypoint"],
        "entrypoint_path": summary["entrypoint_path"],
        "components": _component_rows(summary),
        "ports": {},
        "active": any(item["build_id"] == build_id for item in MASTER.list_deployments()),
    }


@app.post("/api/scale")
async def scale(payload: dict[str, Any]) -> dict[str, Any]:
    tenant_id = str(payload.get("tenant_id", "")).strip() or str(app.state.active_tenant or "").strip()
    if not tenant_id:
        raise HTTPException(status_code=400, detail="tenant_id is required")
    component_id = str(payload.get("component_id", "")).strip()
    if not component_id:
        raise HTTPException(status_code=400, detail="component_id is required")
    try:
        replicas = int(payload.get("replicas"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="replicas must be an integer") from exc

    deployment = await MASTER.scale(tenant_id=tenant_id, component_id=component_id, replicas=replicas)
    append_status("scale_complete", f"{tenant_id}:{component_id}:{replicas}")
    return {
        "tenant_id": tenant_id,
        "component_id": component_id,
        "replicas": replicas,
        "pod_assignments": deployment["placements"],
        "instances": _deployment_instances(deployment),
    }


@app.get("/api/tenants/{tenant_id}/orchestrate")
async def orchestrate_tenant_info(tenant_id: str) -> dict[str, Any]:
    """Informational GET so clicking the link in a browser doesn't return 405."""
    deployment = MASTER._deployments.get(tenant_id)
    if deployment is None:
        raise HTTPException(status_code=404, detail=f"Unknown tenant '{tenant_id}'")
    return {
        "tenant_id": tenant_id,
        "app_id": deployment["app_id"],
        "entrypoint": deployment["entrypoint"],
        "method": "POST",
        "hint": "Send a POST request with a JSON body to invoke the orchestrator.",
        "example_body": {
            "sender": "alice@test.com",
            "subject": "Schedule meeting",
            "body": "Can we find a slot?",
        },
    }


@app.post("/api/tenants/{tenant_id}/orchestrate")
async def orchestrate_tenant(tenant_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return await MASTER.invoke_entrypoint(tenant_id=tenant_id, payload=payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/registry/deployments")
async def registry_deployments() -> dict[str, Any]:
    """Latest deployment snapshots persisted to MongoDB."""
    try:
        from .registry_store import list_deployment_snapshots
    except ImportError:  # pragma: no cover
        from registry_store import list_deployment_snapshots
    try:
        return {"snapshots": list_deployment_snapshots()}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/registry/builds")
async def registry_builds() -> dict[str, Any]:
    """Build artifacts stored in MongoDB."""
    try:
        from .registry_store import list_build_artifacts
    except ImportError:  # pragma: no cover
        from registry_store import list_build_artifacts
    try:
        return {"builds": list_build_artifacts()}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/registry/events")
async def registry_events() -> dict[str, Any]:
    """Platform event log (deploy, scale, stop)."""
    try:
        from .registry_store import list_events
    except ImportError:  # pragma: no cover
        from registry_store import list_events
    try:
        return {"events": list_events()}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/registry/status")
async def registry_status() -> dict[str, Any]:
    """MongoDB connection health and collection stats."""
    try:
        from .registry_store import check_connection
    except ImportError:  # pragma: no cover
        from registry_store import check_connection
    return check_connection()


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
