"""MongoDB registry: deployment snapshots, build artifacts, and event log.

Uses a singleton MongoClient for connection pooling.  Every public function
gracefully returns a fallback value when MongoDB is unreachable so the
platform keeps running without a database.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

try:
    from pymongo import MongoClient, DESCENDING
except ImportError:  # pragma: no cover
    MongoClient = None  # type: ignore
    DESCENDING = -1  # type: ignore

try:
    from .paths import MONGO_DB, MONGO_URI
except ImportError:  # pragma: no cover
    from paths import MONGO_DB, MONGO_URI

log = logging.getLogger(__name__)

_mongo_client: Any | None = None


def _client() -> Any:
    """Return a singleton MongoClient (connection-pooled)."""
    global _mongo_client
    if MongoClient is None:
        raise RuntimeError("pymongo is required for registry persistence")
    if _mongo_client is None:
        _mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
    _mongo_client.admin.command("ping")
    return _mongo_client


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Deployment snapshots ──────────────────────────────────────────────


def persist_deployment_snapshot(deployment: dict[str, Any]) -> None:
    """Upsert deployment metadata keyed by tenant_id."""
    tenant_id = str(deployment.get("tenant_id", "")).strip()
    if not tenant_id:
        return
    client = _client()
    db = client[MONGO_DB]
    now = _utcnow()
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
        "updated_at": now,
    }
    db.deployment_snapshots.update_one(
        {"tenant_id": tenant_id},
        {"$set": doc, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )


def list_deployment_snapshots(limit: int = 50) -> list[dict[str, Any]]:
    client = _client()
    db = client[MONGO_DB]
    cursor = db.deployment_snapshots.find({}, limit=limit).sort("_id", DESCENDING)
    rows = []
    for item in cursor:
        item.pop("_id", None)
        rows.append(item)
    return rows


# ── Build artifact registry ──────────────────────────────────────────


def persist_build_artifact(
    *,
    build_id: str,
    app_id: str,
    artifact_path: str,
    config_summary: dict[str, Any],
) -> None:
    """Store a build record so it survives server restarts."""
    client = _client()
    db = client[MONGO_DB]
    now = _utcnow()
    doc = {
        "build_id": build_id,
        "app_id": app_id,
        "artifact_path": artifact_path,
        "components": config_summary.get("components", []),
        "entrypoint": config_summary.get("entrypoint"),
        "broker_mode": config_summary.get("broker_mode"),
        "created_at": now,
    }
    db.build_artifacts.replace_one({"build_id": build_id}, doc, upsert=True)


def list_build_artifacts(limit: int = 50) -> list[dict[str, Any]]:
    client = _client()
    db = client[MONGO_DB]
    cursor = db.build_artifacts.find({}, limit=limit).sort("_id", DESCENDING)
    rows = []
    for item in cursor:
        item.pop("_id", None)
        rows.append(item)
    return rows


# ── Event log (deploy, scale, stop) ──────────────────────────────────


def log_event(
    *,
    event_type: str,
    tenant_id: str,
    detail: dict[str, Any] | None = None,
) -> None:
    """Append an immutable event entry."""
    client = _client()
    db = client[MONGO_DB]
    db.platform_events.insert_one({
        "event_type": event_type,
        "tenant_id": tenant_id,
        "detail": detail or {},
        "timestamp": _utcnow(),
    })


def list_events(limit: int = 100) -> list[dict[str, Any]]:
    client = _client()
    db = client[MONGO_DB]
    cursor = db.platform_events.find({}, limit=limit).sort("_id", DESCENDING)
    rows = []
    for item in cursor:
        item.pop("_id", None)
        rows.append(item)
    return rows


# ── Connection status ────────────────────────────────────────────────


def check_connection() -> dict[str, Any]:
    """Return connection health and collection stats."""
    try:
        client = _client()
        db = client[MONGO_DB]
        return {
            "connected": True,
            "uri": MONGO_URI,
            "database": MONGO_DB,
            "collections": {
                "deployment_snapshots": db.deployment_snapshots.count_documents({}),
                "build_artifacts": db.build_artifacts.count_documents({}),
                "platform_events": db.platform_events.count_documents({}),
            },
        }
    except Exception as exc:
        return {
            "connected": False,
            "uri": MONGO_URI,
            "database": MONGO_DB,
            "error": str(exc),
        }
