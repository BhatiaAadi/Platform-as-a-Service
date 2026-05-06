from __future__ import annotations

import asyncio
import os
from pathlib import Path
import zipfile

from Platform.master_node import MasterNode
from platform_sdk.telemetry import clear_telemetry, read_telemetry


def _zip_app(source_dir: Path, output_path: Path) -> Path:
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in source_dir.rglob("*"):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            archive.write(path, path.relative_to(source_dir))
    return output_path


def test_master_worker_deploy_scale_and_tenant_isolation(tmp_path, monkeypatch) -> None:
    telemetry_root = tmp_path / "telemetry"
    monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(telemetry_root))
    clear_telemetry(telemetry_root)

    artifact_path = _zip_app(Path("App"), tmp_path / "app.zip")
    master = MasterNode(worker_count=3, data_dir=tmp_path / "platform")

    summary = master.inspect_artifact(artifact_path)
    assert summary["entrypoint"] == "orchestrator"
    assert any(item["component_id"] == "classify" for item in summary["components"])

    artifact = master.build_artifact(artifact_path)

    asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-a"))
    asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-b"))

    result = asyncio.run(
        master.invoke_entrypoint(
            tenant_id="tenant-a",
            payload={
                "sender": "alice@example.com",
                "subject": "Meeting follow up",
                "body": "Can we meet next week and pick a slot?",
            },
        )
    )
    reply = str(result["final_response"]["reply"])
    assert "2026-03-28 10:00" in reply

    tenant_b_runtime_events = read_telemetry(
        tenant_id="tenant-b",
        service="classify",
        status="running",
        root=telemetry_root,
    )
    assert tenant_b_runtime_events == []

    asyncio.run(master.scale(tenant_id="tenant-a", component_id="classify", replicas=3))
    for _ in range(18):
        asyncio.run(
            master.invoke_entrypoint(
                tenant_id="tenant-a",
                payload={
                    "sender": "alice@example.com",
                    "subject": "Meeting reminder",
                    "body": "Need another scheduling option.",
                },
            )
        )

    classify_runtime_events = read_telemetry(
        tenant_id="tenant-a",
        service="classify",
        status="running",
        root=telemetry_root,
    )
    active_nodes = {item["node_id"] for item in classify_runtime_events}
    assert len(active_nodes) >= 2

    tenant_dir = tmp_path / "platform" / "deployments" / "tenant-a"
    assert (tenant_dir / "instances.yaml").exists()
    assert (tenant_dir / "pod.yaml").exists()
