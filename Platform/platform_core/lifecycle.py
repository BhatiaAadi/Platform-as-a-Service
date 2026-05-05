from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

from .commands import run_compose
from .runtime import compose_ps

StatusWriter = Callable[[str, str | None], None]


class ServerLifecycleManager:
    """Starts and validates infrastructure/system services for a deployment."""

    def __init__(self, append_status: StatusWriter) -> None:
        self._append_status = append_status

    def start_communication_service(
        self,
        runtime_root: Path,
        project_name: str,
        compose_file: Path,
        log_file: Path,
        compose_text: str,
    ) -> bool:
        if "\n  kafka:\n" not in compose_text:
            self._append_status("comm_service_skipped", "No Kafka service declared")
            return False

        self._append_status("comm_service_start", "kafka")
        run_compose(runtime_root, project_name, ["up", "-d", "kafka"], log_file, compose_file)
        self._wait_for_running(
            project_name=project_name,
            runtime_root=runtime_root,
            compose_file=compose_file,
            service_name="kafka",
            timeout_seconds=40,
        )
        self._append_status("comm_service_ready", "kafka")
        return True

    def start_system_services(
        self,
        runtime_root: Path,
        project_name: str,
        compose_file: Path,
        log_file: Path,
    ) -> None:
        self._append_status("server_lifecycle_start", project_name)
        run_compose(runtime_root, project_name, ["up", "-d"], log_file, compose_file)
        self._append_status("server_lifecycle_ready", project_name)

    def _wait_for_running(
        self,
        project_name: str,
        runtime_root: Path,
        compose_file: Path,
        service_name: str,
        timeout_seconds: int,
    ) -> None:
        deadline = time.time() + max(1, timeout_seconds)
        while time.time() < deadline:
            state_map = compose_ps(project_name, runtime_root, compose_file)
            state = str(state_map.get(service_name, "")).lower()
            if state.startswith("running"):
                return
            time.sleep(1)
        raise HTTPException(
            status_code=500,
            detail=f"Service '{service_name}' did not become healthy in time",
        )


class AppLifecycleManager:
    """Handles application-internal lifecycle metadata after server startup."""

    def __init__(self, append_status: StatusWriter) -> None:
        self._append_status = append_status

    def initialize_app_internals(
        self,
        entrypoint_id: str,
        entrypoint_port: str,
        entrypoint_path: str,
    ) -> dict[str, Any]:
        details = {
            "entrypoint_id": entrypoint_id,
            "entrypoint_port": str(entrypoint_port),
            "entrypoint_path": entrypoint_path,
        }
        self._append_status("app_lifecycle_initialized", entrypoint_id)
        return details


class MasterLifecycleManager:
    """Coordinates full startup lifecycle for deployments.

    Flow:
    1) verify repository/build artifacts are runnable
    2) set up communication service (Kafka)
    3) assign work for each machine slot
    4) start server lifecycle manager services
    5) hand off to app lifecycle manager internals
    """

    def __init__(self, append_status: StatusWriter) -> None:
        self._append_status = append_status
        self._server = ServerLifecycleManager(append_status=append_status)
        self._app = AppLifecycleManager(append_status=append_status)

    def _assign_pod_workloads(
        self,
        components: list[dict[str, Any]],
        pod_count: int,
        pod_components: list[list[str]] | None = None,
    ) -> list[dict[str, Any]]:
        pods = []
        for pod_idx in range(pod_count):
            pods.append({
                "id": f"pod-{pod_idx + 1}",
                "index": pod_idx,
                "services": [],
            })

        component_ids = {str(comp.get("id", "unknown")) for comp in components}
        if pod_components:
            for pod_idx in range(pod_count):
                for comp_id in pod_components[pod_idx] if pod_idx < len(pod_components) else []:
                    if comp_id not in component_ids:
                        continue
                    svc_name = f"pod-{pod_idx + 1}"
                    pods[pod_idx]["services"].append({
                        "component_id": comp_id,
                        "service_name": svc_name,
                        "pod_index": pod_idx,
                        "status": "pending",
                    })
        else:
            for comp in components:
                target_idx = min(range(pod_count), key=lambda idx: len(pods[idx]["services"]))
                svc_name = f"pod-{target_idx + 1}"
                pods[target_idx]["services"].append({
                    "component_id": comp.get("id", "unknown"),
                    "service_name": svc_name,
                    "pod_index": target_idx,
                    "status": "pending",
                })

        summary = "; ".join(
            f"{pod['id']}={len(pod['services'])} services" for pod in pods
        )
        self._append_status("pod_topology", summary)
        return pods

    def bootstrap(
        self,
        artifact: dict[str, Any],
        runtime_root: Path,
        project_name: str,
        compose_file: Path,
        log_file: Path,
        pod_count: int = 1,
    ) -> dict[str, Any]:
        self._append_status("master_bootstrap_started", project_name)
        self._verify_repository_ready(artifact)

        compose_text = str(artifact.get("compose_deploy", ""))
        comm_started = self._server.start_communication_service(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            log_file=log_file,
            compose_text=compose_text,
        )

        assignments = self._assign_pod_workloads(
            components=list(artifact.get("components", [])),
            pod_count=pod_count,
            pod_components=artifact.get("pod_components"),
        )

        self._server.start_system_services(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            log_file=log_file,
        )
        self._reconcile_pod_runtime_assignments(
            runtime_root=runtime_root,
            project_name=project_name,
            compose_file=compose_file,
            log_file=log_file,
            assignments=assignments,
            components=list(artifact.get("components", [])),
        )

        entrypoint_id = str(artifact.get("entrypoint_id", "orchestrator"))
        ports = artifact.get("ports", {})
        entrypoint_port = str(ports.get(entrypoint_id, "")).strip()
        if not entrypoint_port:
            raise HTTPException(status_code=400, detail="Entrypoint host port is required")

        app_state = self._app.initialize_app_internals(
            entrypoint_id=entrypoint_id,
            entrypoint_port=entrypoint_port,
            entrypoint_path=str(artifact.get("entrypoint_path", "/")),
        )

        self._append_status("master_bootstrap_complete", project_name)
        return {
            "communication_service_started": comm_started,
            "pod_assignments": assignments,
            "app_state": app_state,
        }

    def _reconcile_pod_runtime_assignments(
        self,
        runtime_root: Path,
        project_name: str,
        compose_file: Path,
        log_file: Path,
        assignments: list[dict[str, Any]],
        components: list[dict[str, Any]],
    ) -> None:
        component_ids = [str(comp.get("id", "")).strip() for comp in components]
        component_ids = [comp_id for comp_id in component_ids if comp_id]
        if not component_ids:
            return

        self._append_status("pod_runtime_reconcile_start", f"components={len(component_ids)}")
        for pod in assignments:
            pod_index = int(pod.get("index", 0))
            service_name = f"pod-{pod_index + 1}"
            try:
                run_compose(
                    runtime_root,
                    project_name,
                    ["up", "-d", service_name],
                    log_file,
                    compose_file,
                )
            except HTTPException:
                self._append_status("pod_runtime_reconcile_skip", f"{service_name}:up_failed")
                continue

            assigned = {
                str(svc.get("component_id", "")).strip()
                for svc in pod.get("services", [])
                if str(svc.get("component_id", "")).strip()
            }

            for component_id in component_ids:
                if component_id in assigned:
                    continue
                try:
                    run_compose(
                        runtime_root,
                        project_name,
                        [
                            "exec",
                            "-T",
                            service_name,
                            "sh",
                            "/app/.platform/pod_supervisor.sh",
                            "stop",
                            component_id,
                        ],
                        log_file,
                        compose_file,
                    )
                except HTTPException:
                    self._append_status(
                        "pod_runtime_reconcile_skip",
                        f"{service_name}:{component_id}:stop_failed",
                    )
            for svc in pod.get("services", []):
                svc["status"] = "running"
        self._append_status("pod_runtime_reconcile_complete", f"pods={len(assignments)}")

    def _verify_repository_ready(self, artifact: dict[str, Any]) -> None:
        required = [
            "build_id",
            "components",
            "ports",
            "entrypoint_id",
            "entrypoint_path",
            "images",
            "compose_deploy",
        ]
        missing = [key for key in required if key not in artifact]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Build artifact is incomplete; missing: {', '.join(missing)}",
            )
        self._append_status("repo_verified", str(artifact.get("build_id", "unknown")))


class RequestDispatcher:
    """Simple in-memory round-robin dispatcher for upstream app entrypoints."""

    def __init__(self) -> None:
        self._cursor: dict[str, int] = {}

    def pick_backend(self, deployment_key: str, backends: list[str]) -> str:
        if not backends:
            raise HTTPException(status_code=503, detail="No dispatcher backends available")
        index = self._cursor.get(deployment_key, 0) % len(backends)
        self._cursor[deployment_key] = (index + 1) % len(backends)
        return backends[index]
