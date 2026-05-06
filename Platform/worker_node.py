from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from platform_sdk.base import BaseComponent
from platform_sdk.broker import LocalMockManager, get_local_mock_manager
from platform_sdk.config import AppConfig, ComponentDefinition
from platform_sdk.runtime import RuntimeLoader
from platform_sdk.telemetry import emit_telemetry

try:
    from . import vm_manager
except ImportError:  # pragma: no cover
    import vm_manager  # type: ignore[no-redef]

log = logging.getLogger(__name__)


@dataclass(slots=True)
class ComponentReplica:
    definition: ComponentDefinition
    instance: BaseComponent


class WorkerNode:
    def __init__(
        self,
        node_id: str,
        *,
        root_dir: str | Path | None = None,
        mock_manager: LocalMockManager | None = None,
    ) -> None:
        self.node_id = node_id
        self._mock_manager = mock_manager or get_local_mock_manager()
        self._root_dir = Path(root_dir) if root_dir is not None else Path(__file__).resolve().parent / "data" / "workers" / node_id
        self._root_dir.mkdir(parents=True, exist_ok=True)
        self._loader = RuntimeLoader(
            node_id=node_id,
            tenant_id="system",
            state_root=str(Path(__file__).resolve().parent / "data" / "state"),
            mock_manager=self._mock_manager,
        )
        self._tenants: dict[str, dict[str, Any]] = {}
        self._vms: dict[str, vm_manager.VMInfo] = {}

    async def deploy(
        self,
        *,
        tenant_id: str,
        artifact_path: str | Path,
        component_counts: dict[str, int],
    ) -> dict[str, Any]:
        if tenant_id not in self._tenants:
            await self._prepare_tenant(tenant_id=tenant_id, artifact_path=artifact_path)

        tenant = self._tenants[tenant_id]
        config: AppConfig = tenant["config"]
        for component_id, replicas in component_counts.items():
            await self._set_local_replica_count(
                tenant_id=tenant_id,
                config=config,
                component_id=component_id,
                replicas=replicas,
            )

        self._sync_vm(tenant_id)

        emit_telemetry(
            component_type="Worker",
            tenant_id=tenant_id,
            node_id=self.node_id,
            service="worker.deploy",
            status="ok",
            message="assignment applied",
            payload={"component_counts": component_counts},
        )
        return self.status(tenant_id)

    async def stop_tenant(self, tenant_id: str) -> None:
        tenant = self._tenants.get(tenant_id)
        if not tenant:
            return
        for replicas in tenant["components"].values():
            for replica in list(replicas):
                await replica.instance.stop()
        tenant["components"].clear()
        self._stop_vm(tenant_id)
        emit_telemetry(
            component_type="Worker",
            tenant_id=tenant_id,
            node_id=self.node_id,
            service="worker.stop",
            status="stopped",
            message="tenant stopped",
        )

    async def remove_component_replicas(
        self,
        *,
        tenant_id: str,
        component_id: str,
        count: int,
    ) -> None:
        tenant = self._tenants.get(tenant_id)
        if not tenant or count <= 0:
            return
        replicas = tenant["components"].setdefault(component_id, [])
        while replicas and count > 0:
            replica = replicas.pop()
            await replica.instance.stop()
            count -= 1
        self._sync_vm(tenant_id)

    async def add_component_replicas(
        self,
        *,
        tenant_id: str,
        component_id: str,
        count: int,
    ) -> None:
        tenant = self._tenants.get(tenant_id)
        if not tenant or count <= 0:
            return
        config: AppConfig = tenant["config"]
        current = len(tenant["components"].setdefault(component_id, []))
        await self._set_local_replica_count(
            tenant_id=tenant_id,
            config=config,
            component_id=component_id,
            replicas=current + count,
        )
        self._sync_vm(tenant_id)

    def local_replica_count(self, tenant_id: str, component_id: str) -> int:
        tenant = self._tenants.get(tenant_id)
        if not tenant:
            return 0
        return len(tenant["components"].get(component_id, []))

    def status(self, tenant_id: str | None = None) -> dict[str, Any]:
        tenants = [tenant_id] if tenant_id else sorted(self._tenants.keys())
        payload: dict[str, Any] = {"node_id": self.node_id, "tenants": {}}
        for current_tenant in tenants:
            tenant = self._tenants.get(current_tenant)
            if not tenant:
                continue
            vm = self._vms.get(current_tenant)
            payload["tenants"][current_tenant] = {
                "app_id": tenant["config"].app_id,
                "entrypoint": tenant["config"].entrypoint,
                "components": {
                    component_id: [
                        replica.instance.context.instance_id for replica in replicas
                    ]
                    for component_id, replicas in tenant["components"].items()
                },
                "container_id": vm.container_id if vm else None,
                "container_name": vm.container_name if vm else None,
            }
        return payload

    # ------------------------------------------------------------------
    # Docker VM lifecycle
    # ------------------------------------------------------------------

    def _sync_vm(self, tenant_id: str) -> None:
        """Create or update the Docker container for this worker + tenant."""
        tenant = self._tenants.get(tenant_id)
        if not tenant:
            return
        config: AppConfig = tenant["config"]
        comp_info = [
            {
                "component_id": cid,
                "kind": next(
                    (d.kind for d in config.components if d.component_id == cid),
                    "unknown",
                ),
                "replicas": len(replicas),
            }
            for cid, replicas in tenant["components"].items()
            if replicas
        ]
        if not comp_info:
            self._stop_vm(tenant_id)
            return

        vm = vm_manager.start_vm(
            worker_id=self.node_id,
            tenant_id=tenant_id,
            app_id=config.app_id,
            components=comp_info,
        )
        if vm:
            self._vms[tenant_id] = vm

    def _stop_vm(self, tenant_id: str) -> None:
        vm = self._vms.pop(tenant_id, None)
        if vm:
            vm_manager.stop_vm(vm.container_name)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _prepare_tenant(self, *, tenant_id: str, artifact_path: str | Path) -> None:
        tenant_root = self._root_dir / tenant_id
        if tenant_root.exists():
            shutil.rmtree(tenant_root)
        tenant_root.mkdir(parents=True, exist_ok=True)
        loader = RuntimeLoader(
            node_id=self.node_id,
            tenant_id=tenant_id,
            state_root=str(Path(__file__).resolve().parent / "data" / "state"),
            mock_manager=self._mock_manager,
        )
        app_root = loader.extract_artifact(artifact_path, tenant_root / "app")
        loader.add_app_root(app_root)
        config = loader.load_app(app_root / "config.yaml")
        self._tenants[tenant_id] = {
            "artifact_path": str(artifact_path),
            "app_root": app_root,
            "config": config,
            "loader": loader,
            "components": {item.component_id: [] for item in config.components},
        }
        emit_telemetry(
            component_type="Worker",
            tenant_id=tenant_id,
            node_id=self.node_id,
            service="worker.prepare",
            status="prepared",
            message="artifact extracted and config loaded",
            payload={"artifact_path": str(artifact_path)},
        )

    async def _set_local_replica_count(
        self,
        *,
        tenant_id: str,
        config: AppConfig,
        component_id: str,
        replicas: int,
    ) -> None:
        tenant = self._tenants[tenant_id]
        existing = tenant["components"].setdefault(component_id, [])
        while len(existing) > replicas:
            replica = existing.pop()
            await replica.instance.stop()
        if len(existing) == replicas:
            return

        definition = config.component_map().get(component_id)
        if definition is None:
            raise KeyError(f"Unknown component '{component_id}' for tenant '{tenant_id}'")

        while len(existing) < replicas:
            instance = tenant["loader"].instantiate_component(app_config=config, definition=definition)
            await instance.start()
            existing.append(ComponentReplica(definition=definition, instance=instance))
