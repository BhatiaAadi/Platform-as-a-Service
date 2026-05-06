from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from platform_sdk.broker import LocalMockManager, PlatformClient, PlatformTransportSettings, get_local_mock_manager
from platform_sdk.config import AppConfig, load_app_config
from platform_sdk.runtime import RuntimeLoader
from platform_sdk.telemetry import emit_telemetry, read_telemetry

try:
    from .worker_node import WorkerNode
except ImportError:  # pragma: no cover - script execution fallback
    from worker_node import WorkerNode


@dataclass(slots=True)
class BuildArtifact:
    build_id: str
    app_id: str
    artifact_path: Path
    config_summary: dict[str, Any]
    image_ref: str


class MasterNode:
    def __init__(
        self,
        *,
        worker_count: int = 5,
        data_dir: str | Path | None = None,
        mock_manager: LocalMockManager | None = None,
    ) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Path(__file__).resolve().parent / "data" / "master"
        self._artifacts_dir = self._data_dir / "artifacts"
        self._deployments_dir = self._data_dir / "deployments"
        self._artifacts_dir.mkdir(parents=True, exist_ok=True)
        self._deployments_dir.mkdir(parents=True, exist_ok=True)
        self._mock_manager = mock_manager or get_local_mock_manager()
        self._workers = [
            WorkerNode(
                node_id=f"worker-{index + 1}",
                root_dir=self._data_dir / "workers" / f"worker-{index + 1}",
                mock_manager=self._mock_manager,
            )
            for index in range(max(1, worker_count))
        ]
        self._artifacts: dict[str, BuildArtifact] = {}
        self._deployments: dict[str, dict[str, Any]] = {}

    @property
    def workers(self) -> list[WorkerNode]:
        return list(self._workers)

    def inspect_artifact(self, artifact_path: str | Path) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="inspect-app-") as tmp_dir:
            loader = RuntimeLoader(node_id="inspect", tenant_id="inspect", mock_manager=self._mock_manager)
            app_root = loader.extract_artifact(artifact_path, tmp_dir)
            config = load_app_config(app_root / "config.yaml")
            return self._config_summary(config)

    def build_artifact(self, artifact_path: str | Path) -> BuildArtifact:
        summary = self.inspect_artifact(artifact_path)
        build_id = os.urandom(6).hex()
        destination = self._artifacts_dir / f"{build_id}.zip"
        shutil.copyfile(artifact_path, destination)
        artifact = BuildArtifact(
            build_id=build_id,
            app_id=str(summary["app_id"]),
            artifact_path=destination,
            config_summary=summary,
            image_ref=f"platform/{str(summary['app_id'])}:{build_id}",
        )
        self._artifacts[build_id] = artifact
        emit_telemetry(
            component_type="Master",
            tenant_id="system",
            node_id="master",
            service="master.build",
            status="built",
            message="artifact stored",
            payload={"build_id": build_id, "app_id": artifact.app_id},
        )
        return artifact

    async def deploy(
        self,
        *,
        build_id: str,
        tenant_id: str,
        instances: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        artifact = self._artifacts.get(build_id)
        if artifact is None:
            raise KeyError(f"Unknown build_id '{build_id}'")

        desired = self._desired_instances(artifact.config_summary, instances)
        placements = self._compute_placements(tenant_id=tenant_id, desired=desired)
        for worker, counts in placements.items():
            await worker.deploy(
                tenant_id=tenant_id,
                artifact_path=artifact.artifact_path,
                component_counts=counts,
            )

        summary = {
            "tenant_id": tenant_id,
            "build_id": build_id,
            "app_id": artifact.app_id,
            "entrypoint": artifact.config_summary["entrypoint"],
            "entrypoint_path": artifact.config_summary["entrypoint_path"],
            "instances": desired,
            "build_artifact": str(artifact.artifact_path),
            "image_ref": artifact.image_ref,
            "placements": self._placements_payload(
                placements,
                build_id=build_id,
                app_id=artifact.app_id,
                image_ref=artifact.image_ref,
            ),
        }
        self._deployments[tenant_id] = summary
        self._write_deployment_files(summary)
        try:
            from .registry_store import persist_deployment_snapshot

            persist_deployment_snapshot(summary)
        except Exception:
            pass
        emit_telemetry(
            component_type="Master",
            tenant_id=tenant_id,
            node_id="master",
            service="master.deploy",
            status="deployed",
            message="deployment assigned to worker pool",
            payload={"build_id": build_id, "placements": summary["placements"]},
        )
        return summary

    async def scale(
        self,
        *,
        tenant_id: str,
        component_id: str,
        replicas: int,
    ) -> dict[str, Any]:
        deployment = self._deployments.get(tenant_id)
        if deployment is None:
            raise KeyError(f"Unknown tenant '{tenant_id}'")
        if replicas < 0:
            raise ValueError("replicas must be >= 0")

        current_total = int(deployment["instances"].get(component_id, 0))
        if current_total == replicas:
            return deployment

        if current_total < replicas:
            delta = replicas - current_total
            while delta > 0:
                target = min(
                    self._workers,
                    key=lambda worker: worker.local_replica_count(tenant_id, component_id),
                )
                await target.add_component_replicas(
                    tenant_id=tenant_id,
                    component_id=component_id,
                    count=1,
                )
                delta -= 1
        else:
            delta = current_total - replicas
            while delta > 0:
                target = max(
                    self._workers,
                    key=lambda worker: worker.local_replica_count(tenant_id, component_id),
                )
                await target.remove_component_replicas(
                    tenant_id=tenant_id,
                    component_id=component_id,
                    count=1,
                )
                delta -= 1

        deployment["instances"][component_id] = replicas
        deployment["placements"] = self._placements_payload(
            self._current_placements(tenant_id),
            build_id=str(deployment["build_id"]),
            app_id=str(deployment["app_id"]),
            image_ref=str(deployment.get("image_ref", f"platform/{deployment['app_id']}:{deployment['build_id']}")),
        )
        self._write_deployment_files(deployment)
        try:
            from .registry_store import persist_deployment_snapshot

            persist_deployment_snapshot(deployment)
        except Exception:
            pass
        emit_telemetry(
            component_type="Master",
            tenant_id=tenant_id,
            node_id="master",
            service="master.scale",
            status="scaled",
            message=f"scaled {component_id} to {replicas}",
            payload={"placements": deployment["placements"]},
        )
        return deployment

    async def invoke_entrypoint(
        self,
        *,
        tenant_id: str,
        payload: dict[str, Any],
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        deployment = self._deployments.get(tenant_id)
        if deployment is None:
            raise KeyError(f"Unknown tenant '{tenant_id}'")
        client = PlatformClient(
            PlatformTransportSettings(
                mode="local_mock",
                tenant_id=tenant_id,
                app_id=str(deployment["app_id"]),
            ),
            node_id="master",
            mock_manager=self._mock_manager,
        )
        trace = trace_id or os.urandom(8).hex()
        return await client.call_service(deployment["entrypoint"], trace, payload)

    def list_deployments(self) -> list[dict[str, Any]]:
        return list(self._deployments.values())

    def status(self, tenant_id: str | None = None) -> dict[str, Any]:
        deployments = (
            {tenant_id: self._deployments[tenant_id]}
            if tenant_id and tenant_id in self._deployments
            else self._deployments
        )
        return {
            "deployments": deployments,
            "workers": [worker.status(tenant_id) for worker in self._workers],
            "telemetry": read_telemetry(limit=300, tenant_id=tenant_id),
        }

    def _compute_placements(
        self,
        *,
        tenant_id: str,
        desired: dict[str, int],
    ) -> dict[WorkerNode, dict[str, int]]:
        del tenant_id
        placements: dict[WorkerNode, dict[str, int]] = {worker: {} for worker in self._workers}
        for component_id, replicas in desired.items():
            for _ in range(replicas):
                worker = min(
                    self._workers,
                    key=lambda item: sum(placements[item].values()),
                )
                placements[worker][component_id] = placements[worker].get(component_id, 0) + 1
        return placements

    def _current_placements(self, tenant_id: str) -> dict[WorkerNode, dict[str, int]]:
        placements: dict[WorkerNode, dict[str, int]] = {}
        for worker in self._workers:
            worker_counts: dict[str, int] = {}
            status = worker.status(tenant_id).get("tenants", {}).get(tenant_id, {})
            components = status.get("components", {})
            for component_id, instances in components.items():
                worker_counts[component_id] = len(instances)
            placements[worker] = worker_counts
        return placements

    def _placements_payload(
        self,
        placements: dict[WorkerNode, dict[str, int]],
        *,
        build_id: str,
        app_id: str,
        image_ref: str,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        pod_counter = 0
        for worker in self._workers:
            counts = placements.get(worker, {})
            for component_id, replicas in sorted(counts.items()):
                for replica_index in range(replicas):
                    pod_counter += 1
                    rows.append(
                        {
                            "pod_id": f"pod-{pod_counter}",
                            "node_id": worker.node_id,
                            "artifact_id": build_id,
                            "artifact_path": str(self._artifacts_dir / f"{build_id}.zip"),
                            "image_ref": image_ref,
                            "app_id": app_id,
                            "services": [
                                {
                                    "component_id": component_id,
                                    "status": "running",
                                    "replica_index": replica_index + 1,
                                    "image_ref": image_ref,
                                    "artifact_id": build_id,
                                }
                            ],
                        }
                    )
        return rows

    def _desired_instances(
        self,
        config_summary: dict[str, Any],
        overrides: dict[str, int] | None,
    ) -> dict[str, int]:
        """Replica counts default from app config and can be overridden at deploy time."""
        desired = {
            str(item["component_id"]): max(1, int(item.get("instances", 1)))
            for item in config_summary["components"]
        }
        if overrides:
            for component_id, value in overrides.items():
                desired[component_id] = max(0, int(value))
        return desired

    def _write_deployment_files(self, deployment: dict[str, Any]) -> None:
        tenant_root = self._deployments_dir / deployment["tenant_id"]
        tenant_root.mkdir(parents=True, exist_ok=True)
        instances_path = tenant_root / "instances.yaml"
        pod_path = tenant_root / "pod.yaml"
        instances_path.write_text(
            yaml.safe_dump({"instances": deployment["instances"]}, sort_keys=True),
            encoding="utf-8",
        )
        pod_path.write_text(
            yaml.safe_dump({"placements": deployment["placements"]}, sort_keys=False),
            encoding="utf-8",
        )
        metadata_path = tenant_root / "deployment.json"
        metadata_path.write_text(json.dumps(deployment, indent=2), encoding="utf-8")

    def _config_summary(self, config: AppConfig) -> dict[str, Any]:
        return {
            "app_id": config.app_id,
            "entrypoint": config.entrypoint,
            "entrypoint_path": config.entrypoint_path,
            "broker_mode": config.broker_mode,
            "components": [
                {
                    "component_id": item.component_id,
                    "kind": item.kind,
                    "class_path": item.class_path,
                    "instances": item.instances,
                    "route": item.route,
                    "expose_http": item.expose_http,
                }
                for item in config.components
            ],
        }
