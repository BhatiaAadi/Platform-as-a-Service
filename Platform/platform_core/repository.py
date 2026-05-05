from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Callable

import gridfs
from bson import ObjectId
from fastapi import HTTPException
from pymongo import DESCENDING, MongoClient

from .commands import run_cmd
from .config import MONGO_DB, MONGO_URI, RUNTIME_DIR

StatusWriter = Callable[[str, str | None], None]


def mongo_handles() -> tuple[MongoClient, Any, gridfs.GridFS]:
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    db = client[MONGO_DB]
    db.command("ping")
    return client, db, gridfs.GridFS(db)


def store_build_artifact(
    build_id: str,
    deployment_id: str,
    app_id: str,
    entrypoint_id: str,
    entrypoint_path: str,
    components: list[dict[str, Any]],
    ports: dict[str, str],
    pod_components: list[list[str]],
    image_tags: dict[str, str],
    deploy_compose: str,
    log_file: Path,
    append_status: StatusWriter,
) -> None:
    append_status("repo_store_started", build_id)
    client, db, fs = mongo_handles()
    try:
        images = []
        for service, image in image_tags.items():
            append_status("image_export", image)
            with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as tmp:
                tmp_path = Path(tmp.name)
            try:
                run_cmd(["docker", "save", "-o", str(tmp_path), image], cwd=None, log_file=log_file)
                file_id = fs.put(tmp_path.read_bytes(), filename=f"{build_id}-{service}.tar")
            finally:
                if tmp_path.exists():
                    tmp_path.unlink()
            images.append({"service": service, "image": image, "file_id": str(file_id)})

        db.artifacts.insert_one(
            {
                "build_id": build_id,
                "deployment_id": deployment_id,
                "app_id": app_id,
                "entrypoint_id": entrypoint_id,
                "entrypoint_path": entrypoint_path,
                "components": components,
                "ports": ports,
                "pod_components": pod_components,
                "compose_deploy": deploy_compose,
                "images": images,
            }
        )
        append_status("repo_store_complete", build_id)
    finally:
        client.close()


def load_build_artifact(build_id: str | None, deployment_id: str | None) -> dict[str, Any]:
    client, db, _ = mongo_handles()
    try:
        if build_id:
            doc = db.artifacts.find_one({"build_id": build_id})
        elif deployment_id:
            doc = db.artifacts.find_one({"deployment_id": deployment_id}, sort=[("_id", DESCENDING)])
        else:
            raise HTTPException(status_code=400, detail="build_id or deployment_id is required")

        if not doc:
            raise HTTPException(status_code=404, detail="Build artifact not found in repository")
        return doc
    finally:
        client.close()


def list_build_artifacts(limit: int = 50) -> list[dict[str, Any]]:
    client, db, _ = mongo_handles()
    try:
        docs = list(
            db.artifacts.find(
                {},
                {"_id": 1, "build_id": 1, "deployment_id": 1, "app_id": 1},
            )
            .sort("_id", DESCENDING)
            .limit(limit)
        )
        return [
            {
                "build_id": str(doc.get("build_id", "")),
                "deployment_id": str(doc.get("deployment_id", "")),
                "app_id": str(doc.get("app_id", "app")),
                "created_at": int(doc["_id"].generation_time.timestamp())
                if isinstance(doc.get("_id"), ObjectId)
                else None,
            }
            for doc in docs
        ]
    finally:
        client.close()


def restore_images_from_artifact(
    artifact: dict[str, Any],
    log_file: Path,
    append_status: StatusWriter,
) -> None:
    client, _, fs = mongo_handles()
    try:
        for image_info in artifact.get("images", []):
            file_id = ObjectId(image_info["file_id"])
            grid_out = fs.get(file_id)
            with tempfile.NamedTemporaryFile(suffix=".tar", delete=False) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(grid_out.read())
            try:
                append_status("image_import", image_info["image"])
                run_cmd(["docker", "load", "-i", str(tmp_path)], cwd=None, log_file=log_file)
            finally:
                if tmp_path.exists():
                    tmp_path.unlink()
    finally:
        client.close()


def materialize_deploy_compose(build_id: str, compose_text: str) -> tuple[Path, Path]:
    runtime_root = RUNTIME_DIR / f"deploy_{build_id}"
    runtime_root.mkdir(parents=True, exist_ok=True)
    compose_file = runtime_root / "docker-compose.deploy.yml"
    compose_file.write_text(compose_text, encoding="utf-8")
    return runtime_root, compose_file
