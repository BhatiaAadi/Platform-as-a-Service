"""HTTP API end-to-end test using TestClient against platform_service.py.

Validates the full API lifecycle:
  POST /api/inspect  (upload zip)
  POST /api/build    (build artifact)
  POST /api/deploy   (deploy to workers)
  POST /api/tenants/{tenant_id}/orchestrate  (invoke entrypoint)
  GET  /api/status
  GET  /api/logs
  GET  /api/deployments
  GET  /api/deployments/{build_id}
  POST /api/scale
"""

from __future__ import annotations

import io
import os
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = REPO_ROOT / "App"


def _make_app_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in APP_ROOT.rglob("*"):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            archive.write(path, path.relative_to(APP_ROOT))
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
    monkeypatch.setenv("PLATFORM_STATE_DIR", str(tmp_path / "state"))

    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))

    monkeypatch.setenv("PLATFORM_WORKERS", "3")

    import Platform.platform_service as ps
    ps.DATA_DIR = tmp_path / "api"
    ps.UPLOADS_DIR = ps.DATA_DIR / "uploads"
    ps.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

    from platform_sdk.broker import LocalMockManager
    mock_mgr = LocalMockManager()

    from Platform.master_node import MasterNode
    ps.MASTER = MasterNode(
        worker_count=3,
        data_dir=tmp_path / "runtime",
        mock_manager=mock_mgr,
    )
    ps.app.state.uploads = {}
    ps.app.state.builds = {}
    ps.app.state.active_tenant = ""

    from platform_sdk.telemetry import clear_telemetry
    clear_telemetry(tmp_path / "telemetry")

    from starlette.testclient import TestClient
    yield TestClient(ps.app)


class TestHTTPAPILifecycle:
    def test_static_files_served(self, client) -> None:
        r = client.get("/")
        assert r.status_code == 200
        assert "InboxPilot Platform" in r.text

        r = client.get("/style.css")
        assert r.status_code == 200

        r = client.get("/script.js")
        assert r.status_code == 200

    def test_full_api_lifecycle(self, client) -> None:
        zip_data = _make_app_zip()

        # 1. Inspect
        r = client.post(
            "/api/inspect",
            files={"file": ("app.zip", io.BytesIO(zip_data), "application/zip")},
        )
        assert r.status_code == 200
        inspect_data = r.json()
        assert inspect_data["app_id"] == "inboxpilot"
        assert len(inspect_data["components"]) == 7
        deployment_id = inspect_data["deployment_id"]

        comp_ids = {c["id"] for c in inspect_data["components"]}
        assert comp_ids == {"orchestrator", "classify", "fetch", "respond", "calendar", "imap", "draft"}

        # 2. Build
        r = client.post(
            "/api/build",
            json={"deployment_id": deployment_id},
        )
        assert r.status_code == 200
        build_data = r.json()
        assert build_data["build_id"]
        assert build_data["image_count"] == 1
        assert build_data["image_ref"].startswith("platform/inboxpilot:")
        build_id = build_data["build_id"]

        # 3. Deploy
        r = client.post(
            "/api/deploy",
            json={"build_id": build_id, "tenant_id": "tenant-http"},
        )
        assert r.status_code == 200
        deploy_data = r.json()
        assert deploy_data["app_id"] == "inboxpilot"
        assert deploy_data["project_name"] == "tenant-http"
        assert "orchestrator_api" in deploy_data
        assert deploy_data["pod_assignments"]
        assert deploy_data["instances"]

        # 4. Orchestrate (invoke entrypoint)
        r = client.post(
            "/api/tenants/tenant-http/orchestrate",
            json={
                "sender": "alice@test.com",
                "subject": "Schedule meeting",
                "body": "Can we find a slot?",
            },
        )
        assert r.status_code == 200
        result = r.json()
        assert "trace_id" in result
        assert "steps" in result
        assert len(result["steps"]) == 3
        reply = result["final_response"]["reply"]
        assert "2026-03-28 10:00" in reply

        # 5. Status
        r = client.get("/api/status")
        assert r.status_code == 200
        status = r.json()
        assert status["workers"]
        assert status["active"]

        # 6. Logs
        r = client.get("/api/logs")
        assert r.status_code == 200
        log_data = r.json()
        assert isinstance(log_data["lines"], list)

        # 7. Deployments
        r = client.get("/api/deployments")
        assert r.status_code == 200
        deployments = r.json()["deployments"]
        assert len(deployments) >= 1
        assert any(d["deployment_id"] == "tenant-http" for d in deployments)

        # 8. Deployment details
        r = client.get(f"/api/deployments/{build_id}")
        assert r.status_code == 200
        details = r.json()
        assert details["app_id"] == "inboxpilot"
        assert details["active"] is True
        assert len(details["components"]) == 7

        # 9. Scale
        r = client.post(
            "/api/scale",
            json={"component_id": "classify", "replicas": 3},
        )
        assert r.status_code == 200
        scale_data = r.json()
        assert scale_data["replicas"] == 3
        assert scale_data["component_id"] == "classify"

    def test_inspect_rejects_non_zip(self, client) -> None:
        r = client.post(
            "/api/inspect",
            files={"file": ("app.txt", io.BytesIO(b"not a zip"), "text/plain")},
        )
        assert r.status_code == 400

    def test_build_rejects_unknown_deployment(self, client) -> None:
        r = client.post("/api/build", json={"deployment_id": "nonexistent"})
        assert r.status_code == 404

    def test_deploy_rejects_missing_build_id(self, client) -> None:
        r = client.post("/api/deploy", json={})
        assert r.status_code == 400

    def test_orchestrate_rejects_unknown_tenant(self, client) -> None:
        r = client.post(
            "/api/tenants/nonexistent/orchestrate",
            json={"sender": "x", "subject": "y", "body": "z"},
        )
        assert r.status_code == 404
