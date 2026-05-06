"""MongoDB registry: deployment snapshots (instances.yaml + pod.yaml materialization)."""

from __future__ import annotations

import json
from typing import Any

try:
    from pymongo import MongoClient
except ImportError:  # pragma: no cover
    MongoClient = None  # type: ignore

try:
    from .paths import MONGO_DB, MONGO_URI
except ImportError:  # pragma: no cover
    from paths import MONGO_DB, MONGO_URI


def _client() -> Any:
    if MongoClient is None:
        raise RuntimeError("pymongo is required for registry persistence")
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")
    return client


def _masked_uri() -> str:
    if "@" not in MONGO_URI:
        return MONGO_URI
    scheme, _, rest = MONGO_URI.partition("://")
    _, _, host = rest.rpartition("@")
    return f"{scheme}://***@{host}"


def registry_status() -> dict[str, Any]:
    """Connection metadata for the web UI without exposing credentials."""
    payload: dict[str, Any] = {
        "ok": False,
        "uri": _masked_uri(),
        "database": MONGO_DB,
        "collection": "deployment_snapshots",
        "pymongo_available": MongoClient is not None,
        "message": "",
        "snapshot_count": None,
    }
    if MongoClient is None:
        payload["message"] = "pymongo is not installed"
        return payload

    try:
        client = _client()
        try:
            payload["snapshot_count"] = client[MONGO_DB].deployment_snapshots.count_documents({})
            payload["ok"] = True
            payload["message"] = "MongoDB registry is reachable"
            return payload
        finally:
            client.close()
    except Exception as exc:
        payload["message"] = str(exc)
        return payload


def persist_deployment_snapshot(deployment: dict[str, Any]) -> None:
    """Upsert deployment metadata and generated YAML views for observability."""
    tenant_id = str(deployment.get("tenant_id", "")).strip()
    if not tenant_id:
        return
    client = _client()
    try:
        db = client[MONGO_DB]
        doc = {
            "tenant_id": tenant_id,
            "build_id": deployment.get("build_id"),
            "app_id": deployment.get("app_id"),
            "entrypoint": deployment.get("entrypoint"),
            "instances": deployment.get("instances", {}),
            "placements": deployment.get("placements", []),
            "instances_yaml": json.dumps({"instances": deployment.get("instances", {})}, indent=2),
            "pod_yaml": json.dumps({"placements": deployment.get("placements", [])}, indent=2),
            "deployment_json": json.dumps(deployment, indent=2),
        }
        db.deployment_snapshots.replace_one({"tenant_id": tenant_id}, doc, upsert=True)
    finally:
        client.close()


def list_deployment_snapshots(limit: int = 50) -> list[dict[str, Any]]:
    client = _client()
    try:
        db = client[MONGO_DB]
        cursor = db.deployment_snapshots.find({}, limit=limit).sort("_id", -1)
        rows = []
        for item in cursor:
            item.pop("_id", None)
            rows.append(item)
        return rows
    finally:
        client.close()
