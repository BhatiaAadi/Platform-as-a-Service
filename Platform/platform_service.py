from __future__ import annotations

import json
import os
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse


DATA_DIR = Path(__file__).resolve().parent / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
DEPLOYMENTS_DIR = DATA_DIR / "deployments"
ACTIVE_FILE = DATA_DIR / "active.json"

REQUIRED_PORTS = {
    "orchestrator": "ORCH_PORT",
    "classify": "CLASSIFY_PORT",
    "fetch": "FETCH_PORT",
    "respond": "RESPOND_PORT",
    "calendar": "CALENDAR_PORT",
    "imap": "IMAP_PORT",
    "draft": "DRAFT_PORT",
}

app = FastAPI(title="InboxPilot Platform")


def _load_active() -> dict[str, Any] | None:
    if not ACTIVE_FILE.exists():
        return None
    return json.loads(ACTIVE_FILE.read_text(encoding="utf-8"))


def _save_active(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _validate_ports(payload: dict[str, Any]) -> dict[str, str]:
    ports = payload.get("ports")
    if not isinstance(ports, dict):
        raise HTTPException(status_code=400, detail="Missing ports configuration")
    missing = [key for key in REQUIRED_PORTS if key not in ports]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing ports: {', '.join(missing)}")
    return {key: str(value) for key, value in ports.items()}


def _write_env(ports: dict[str, str], app_root: Path) -> None:
    lines = []
    for key, env_key in REQUIRED_PORTS.items():
        lines.append(f"{env_key}={ports[key]}")
    (app_root / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _find_app_root(extract_dir: Path) -> Path:
    direct = extract_dir / "docker-compose.yml"
    if direct.exists():
        return extract_dir
    candidates = list(extract_dir.rglob("docker-compose.yml"))
    if len(candidates) == 1:
        return candidates[0].parent
    raise HTTPException(status_code=400, detail="docker-compose.yml not found in zip")


def _run_compose(app_root: Path, project_name: str, args: list[str]) -> str:
    result = subprocess.run(
        ["docker", "compose", "--project-name", project_name] + args,
        cwd=str(app_root),
        capture_output=True,
        text=True,
    )
    output = (result.stdout or "") + (result.stderr or "")
    if result.returncode != 0:
        raise HTTPException(status_code=500, detail=output.strip() or "Docker compose failed")
    return output.strip()


@app.get("/")
async def index() -> FileResponse:
    web_root = Path(__file__).resolve().parent / "web" / "index.html"
    return FileResponse(web_root)


@app.post("/api/deploy")
async def deploy(file: UploadFile = File(...), payload: str = Form(...)) -> dict[str, Any]:
    if not file.filename.endswith(".zip"):
        raise HTTPException(status_code=400, detail="Only .zip files are supported")
    try:
        payload_data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid payload JSON") from exc

    ports = _validate_ports(payload_data)

    deployment_id = os.urandom(4).hex()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    DEPLOYMENTS_DIR.mkdir(parents=True, exist_ok=True)

    zip_path = UPLOADS_DIR / f"{deployment_id}.zip"
    content = await file.read()
    zip_path.write_bytes(content)

    extract_dir = DEPLOYMENTS_DIR / deployment_id
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(extract_dir)

    app_root = _find_app_root(extract_dir)
    _write_env(ports, app_root)

    active = _load_active()
    if active:
        previous_root = Path(active["app_root"])
        _run_compose(previous_root, active["project_name"], ["down"])

    project_name = f"inboxpilot_{deployment_id}"
    compose_output = _run_compose(app_root, project_name, ["up", "--build", "-d"])

    _save_active(
        {
            "deployment_id": deployment_id,
            "project_name": project_name,
            "app_root": str(app_root),
            "orchestrator_port": ports["orchestrator"],
        }
    )

    return {
        "deployment_id": deployment_id,
        "project_name": project_name,
        "output": compose_output,
    }


@app.post("/api/orchestrate")
async def orchestrate(payload: dict[str, Any]) -> dict[str, Any]:
    active = _load_active()
    if not active:
        raise HTTPException(status_code=400, detail="No active deployment")
    orchestrator_port = active["orchestrator_port"]
    orchestrator_url = f"http://localhost:{orchestrator_port}/orchestrate"
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(orchestrator_url, json=payload)
        if response.status_code >= 400:
            raise HTTPException(status_code=response.status_code, detail=response.text)
        return response.json()


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
