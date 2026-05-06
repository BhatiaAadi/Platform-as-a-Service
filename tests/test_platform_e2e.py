"""End-to-end platform integration test covering all refactor.md phases.

Phase 1 — Observability: telemetry hub, structured logging, platform monitor
Phase 2 — SDK: base classes, local mock broker, config parsing, app refactoring
Phase 3 — Compute Pool: worker daemon, dynamic class loading, master node
Phase 4 — Multi-Tenancy: namespace injection, data/state isolation
Phase 5 — Orchestration & Scaling: deploy flow, dynamic scaling, load balancing
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = REPO_ROOT / "App"


def _zip_app(source_dir: Path, output_path: Path) -> Path:
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in source_dir.rglob("*"):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            archive.write(path, path.relative_to(source_dir))
    return output_path


# ---------------------------------------------------------------------------
# Phase 1: Foundation & Observability Layer
# ---------------------------------------------------------------------------

class TestPhase1Observability:
    """1.1 Centralized Telemetry Hub
    1.2 Standardized Structured JSON Logging
    1.3 Observability UI/CLI (platform_monitor)
    """

    def test_telemetry_emit_and_read(self, tmp_path: Path) -> None:
        """Telemetry hub ingests structured events and supports filtering."""
        from platform_sdk.telemetry import clear_telemetry, emit_telemetry, read_telemetry

        clear_telemetry(tmp_path)

        emit_telemetry(
            component_type="Master",
            tenant_id="tenant-obs",
            node_id="master-0",
            service="deploy",
            message="deploy started",
            status="info",
            root=tmp_path,
        )
        emit_telemetry(
            component_type="Worker",
            tenant_id="tenant-obs",
            node_id="worker-1",
            service="classify",
            message="message handled",
            status="ok",
            payload={"latency_ms": 42},
            root=tmp_path,
        )
        emit_telemetry(
            component_type="Worker",
            tenant_id="tenant-other",
            node_id="worker-2",
            service="fetch",
            message="processing",
            status="running",
            root=tmp_path,
        )

        all_events = read_telemetry(root=tmp_path, limit=None)
        assert len(all_events) == 3

        filtered = read_telemetry(tenant_id="tenant-obs", root=tmp_path)
        assert len(filtered) == 2
        assert all(e["tenant_id"] == "tenant-obs" for e in filtered)

        by_node = read_telemetry(node_id="worker-1", root=tmp_path)
        assert len(by_node) == 1
        assert by_node[0]["service"] == "classify"

    def test_structured_json_format(self, tmp_path: Path) -> None:
        """Each telemetry event is valid JSON with required fields."""
        from platform_sdk.telemetry import clear_telemetry, emit_telemetry, telemetry_file

        clear_telemetry(tmp_path)
        emit_telemetry(
            component_type="App",
            tenant_id="t-fmt",
            node_id="node-fmt",
            service="orchestrator",
            message="test format",
            status="info",
            payload={"key": "value"},
            root=tmp_path,
        )

        raw = telemetry_file(tmp_path).read_text(encoding="utf-8").strip()
        event = json.loads(raw)
        required_keys = {"timestamp", "component_type", "tenant_id", "node_id", "message", "status"}
        assert required_keys.issubset(event.keys()), f"Missing keys: {required_keys - event.keys()}"

    def test_platform_monitor_format_line(self) -> None:
        """The CLI monitor formats events into a readable string."""
        from Platform.observability.platform_monitor import _format_line

        event = {
            "timestamp": "2026-05-06T10:00:00.000Z",
            "component_type": "Worker",
            "tenant_id": "tenant-a",
            "node_id": "worker-1",
            "service": "classify",
            "status": "ok",
            "message": "handled request",
        }
        line = _format_line(event)
        assert "tenant=tenant-a" in line
        assert "node=worker-1" in line
        assert "status=ok" in line

    def test_structured_telemetry_logger(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """StructuredTelemetryLogger emits structured events via the hub."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path))
        from platform_sdk.telemetry import clear_telemetry, read_telemetry
        clear_telemetry(tmp_path)

        from Platform.observability.logger import get_structured_logger
        logger = get_structured_logger(
            "test-logger",
            component_type="Worker",
            tenant_id="tenant-log",
            node_id="worker-log",
            service="test-service",
        )
        logger.info("started processing", payload={"batch_size": 10})
        logger.warning("slow query")
        logger.error("crash")

        events = read_telemetry(tenant_id="tenant-log", root=tmp_path)
        assert len(events) == 3
        assert events[0]["status"] == "info"
        assert events[1]["status"] == "warning"
        assert events[2]["status"] == "error"


# ---------------------------------------------------------------------------
# Phase 2: Platform SDK Extraction & Refactoring
# ---------------------------------------------------------------------------

class TestPhase2SDK:
    """2.1 platform-sdk with LocalMockManager
    2.2 Base classes (BaseAgent, BaseService, BaseTool)
    2.3 Refactored app uses SDK base classes
    """

    def test_config_yaml_rejects_instances_field(self, tmp_path: Path) -> None:
        """Replica counts belong in deploy-time ``instances.yaml``, not in artefact YAML."""
        from platform_sdk.config import load_app_config

        bad = tmp_path / "bad.yaml"
        bad.write_text(
            """
app:
  app_id: "x"
  entrypoint: "svc"
platform: {broker: local_mock}
messaging:
  request_topic: a
  response_topic: b
  trace_topic: c
  kafka: {bootstrap_servers: kafka:9092}
components:
  svc:
    kind: service
    class_path: mod.Svc
    instances: 2
""",
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="instances"):
            load_app_config(bad)

    def test_sdk_config_parsing(self) -> None:
        """SDK can parse config.yaml and produce AppConfig with component list."""
        from platform_sdk.config import load_app_config

        config = load_app_config(APP_ROOT / "config.yaml")
        assert config.app_id == "inboxpilot"
        assert config.entrypoint == "orchestrator"
        assert config.broker_mode == "local_mock"
        assert len(config.components) == 7

        comp_ids = {c.component_id for c in config.components}
        assert comp_ids == {"orchestrator", "classify", "fetch", "respond", "calendar", "imap", "draft"}

        component_map = config.component_map()
        classify = component_map["classify"]
        assert classify.kind == "agent"
        assert classify.class_path == "inboxpilot.agents.classify_agent.ClassifyAgent"

    def test_base_classes_exist(self) -> None:
        """SDK exposes BaseAgent, BaseTool, BaseService, and ComponentContext."""
        from platform_sdk import BaseAgent, BaseComponent, BaseService, BaseTool, ComponentContext
        assert issubclass(BaseAgent, BaseComponent)
        assert issubclass(BaseTool, BaseComponent)
        assert issubclass(BaseService, BaseComponent)
        assert BaseAgent.component_kind == "agent"
        assert BaseTool.component_kind == "tool"
        assert BaseService.component_kind == "service"

    def test_local_mock_broker_registration_and_dispatch(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """LocalMockManager correctly registers handlers, dispatches with round-robin, and deregisters."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path)

        from platform_sdk import BaseTool, BrokerClient, BrokerSettings, ComponentContext
        from platform_sdk.broker import LocalMockManager

        manager = LocalMockManager()

        class CounterTool(BaseTool):
            call_count = 0
            async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
                CounterTool.call_count += 1
                return {"count": CounterTool.call_count, "instance": self.context.instance_id}

        async def scenario() -> None:
            app_cfg = {"app": {"app_id": "demo-app"}}
            instances = []
            for i in range(3):
                tool = CounterTool(
                    context=ComponentContext(
                        tenant_id="t-broker",
                        node_id=f"node-{i}",
                        component_id="counter",
                        instance_id=f"counter-{i}",
                        component_kind="tool",
                        app_config=app_cfg,
                    ),
                    mock_manager=manager,
                )
                await tool.start()
                instances.append(tool)

            client = BrokerClient(
                BrokerSettings(mode="local_mock", tenant_id="t-broker", app_id="demo-app"),
                mock_manager=manager,
            )

            results = []
            for trace in range(6):
                result = await client.call_tool("counter", f"trace-{trace}", {"v": trace})
                results.append(result)

            instance_ids = [r["instance"] for r in results]
            assert instance_ids == ["counter-0", "counter-1", "counter-2", "counter-0", "counter-1", "counter-2"]

            for inst in reversed(instances):
                await inst.stop()

            registered = manager.instances(
                tenant_id="t-broker", app_id="demo-app", component_kind="tool", component_name="counter"
            )
            assert len(registered) == 0

        asyncio.run(scenario())

    def test_app_agents_extend_sdk_base(self) -> None:
        """App agents/tools correctly extend SDK base classes."""
        sys_path_backup = sys.path.copy()
        if str(APP_ROOT) not in sys.path:
            sys.path.insert(0, str(APP_ROOT))
        try:
            from platform_sdk import BaseAgent, BaseService, BaseTool
            from inboxpilot.agents.classify_agent import ClassifyAgent
            from inboxpilot.agents.fetch_agent import FetchAgent
            from inboxpilot.agents.respond_agent import RespondAgent
            from inboxpilot.services.orchestrator_service import OrchestratorService
            from inboxpilot.tools.calendar_tool import CalendarTool
            from inboxpilot.tools.imap_tool import ImapTool
            from inboxpilot.tools.draft_tool import DraftTool

            assert issubclass(ClassifyAgent, BaseAgent)
            assert issubclass(FetchAgent, BaseAgent)
            assert issubclass(RespondAgent, BaseAgent)
            assert issubclass(OrchestratorService, BaseService)
            assert issubclass(CalendarTool, BaseTool)
            assert issubclass(ImapTool, BaseTool)
            assert issubclass(DraftTool, BaseTool)
        finally:
            sys.path = sys_path_backup

    def test_broker_namespace_injection(self) -> None:
        """BrokerSettings applies tenant-prefixed namespacing to topics and groups."""
        from platform_sdk.broker import BrokerSettings

        settings = BrokerSettings(mode="kafka", tenant_id="acme-corp")
        assert settings.namespaced_topic("requests") == "acme-corp.requests"
        assert settings.namespaced_group("workers") == "acme-corp.workers"

        settings2 = BrokerSettings(mode="kafka", tenant_id="beta inc")
        assert settings2.namespaced_topic("events") == "beta-inc.events"


# ---------------------------------------------------------------------------
# Phase 3: Simulated Platform Compute Pool
# ---------------------------------------------------------------------------

class TestPhase3ComputePool:
    """3.1 Worker Daemon
    3.2 Dynamic Class Loading
    3.3 Master Node
    """

    def test_worker_deploy_and_dynamic_class_loading(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Worker extracts zip, dynamically loads classes from config, instantiates components."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        from platform_sdk.broker import LocalMockManager
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        manager = LocalMockManager()

        from Platform.worker_node import WorkerNode
        worker = WorkerNode(
            node_id="test-worker",
            root_dir=tmp_path / "worker",
            mock_manager=manager,
        )

        async def scenario() -> None:
            status_before = worker.status("tenant-w")
            assert "tenant-w" not in status_before.get("tenants", {})

            await worker.deploy(
                tenant_id="tenant-w",
                artifact_path=artifact_path,
                component_counts={"classify": 1, "calendar": 1},
            )

            status_after = worker.status("tenant-w")
            tenant_info = status_after["tenants"]["tenant-w"]
            assert len(tenant_info["components"]["classify"]) == 1
            assert len(tenant_info["components"]["calendar"]) == 1

            response = await manager.call(
                tenant_id="tenant-w",
                app_id="inboxpilot",
                component_kind="agent",
                component_name="classify",
                trace_id="trace-w1",
                payload={"email": {"subject": "schedule meeting", "body": "pick a slot"}},
            )
            assert response["data"]["category"] == "meeting"

        asyncio.run(scenario())

    def test_master_node_inspect_and_build(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Master node inspects an artifact zip and builds it."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")

        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=2, data_dir=tmp_path / "platform")

        summary = master.inspect_artifact(artifact_path)
        assert summary["app_id"] == "inboxpilot"
        assert summary["entrypoint"] == "orchestrator"
        assert summary["entrypoint_path"] == "/orchestrate"
        assert len(summary["components"]) == 7

        artifact = master.build_artifact(artifact_path)
        assert artifact.build_id
        assert artifact.app_id == "inboxpilot"
        assert artifact.artifact_path.exists()

    def test_master_deploy_assigns_to_workers(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Master distributes component replicas across the worker pool."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry, read_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=3, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)

        deployment = asyncio.run(
            master.deploy(build_id=artifact.build_id, tenant_id="tenant-deploy")
        )
        assert deployment["tenant_id"] == "tenant-deploy"
        assert deployment["app_id"] == "inboxpilot"
        assert deployment["entrypoint"] == "orchestrator"

        total_instances = sum(deployment["instances"].values())
        assert total_instances == 7  # 7 components x 1 instance each

        all_services = []
        for pod in deployment["placements"]:
            all_services.extend(pod.get("services", []))
        assert len(all_services) == 7

        workers_with_services = sum(
            1 for pod in deployment["placements"] if pod.get("services")
        )
        assert workers_with_services >= 2

        deploy_events = read_telemetry(
            component_type="Master",
            status="deployed",
            root=tmp_path / "telemetry",
        )
        assert len(deploy_events) >= 1


# ---------------------------------------------------------------------------
# Phase 4: Multi-Tenancy & Namespacing
# ---------------------------------------------------------------------------

class TestPhase4MultiTenancy:
    """4.1 Namespace Injection (tenant-prefixed topics/groups)
    4.2 Data & State Isolation
    """

    def test_tenant_isolation_no_cross_talk(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Deploy the same app for two tenants; messages to tenant-A don't affect tenant-B."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry, read_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=3, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)

        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-A"))
        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-B"))

        clear_telemetry(tmp_path / "telemetry")

        result_a = asyncio.run(master.invoke_entrypoint(
            tenant_id="tenant-A",
            payload={
                "sender": "alice@example.com",
                "subject": "meeting request",
                "body": "Let's schedule a time",
            },
        ))
        assert "final_response" in result_a
        assert result_a["final_response"]["reply"]

        tenant_b_classify = read_telemetry(
            tenant_id="tenant-B",
            service="classify",
            status="running",
            root=tmp_path / "telemetry",
        )
        assert tenant_b_classify == [], "Tenant B classify should NOT be invoked by tenant A request"

        tenant_a_classify = read_telemetry(
            tenant_id="tenant-A",
            service="classify",
            status="running",
            root=tmp_path / "telemetry",
        )
        assert len(tenant_a_classify) >= 1, "Tenant A classify SHOULD be invoked"

    def test_state_store_namespace_isolation(self, tmp_path: Path) -> None:
        """NamespacedStateStore isolates state by tenant ID."""
        from platform_sdk.state_store import NamespacedStateStore

        store_a = NamespacedStateStore("tenant-alpha", root=tmp_path)
        store_b = NamespacedStateStore("tenant-beta", root=tmp_path)

        store_a.write("session", {"user": "alice"})
        store_b.write("session", {"user": "bob"})

        assert store_a.read("session")["user"] == "alice"
        assert store_b.read("session")["user"] == "bob"

        assert store_a.namespace_name("session") != store_b.namespace_name("session")

        store_a.append("history", {"action": "login"})
        store_a.append("history", {"action": "query"})
        history = store_a.read("history")
        assert len(history) == 2

        assert store_b.read("history") is None

    def test_kafka_broker_namespaces_topics(self) -> None:
        """KafkaBroker uses namespaced topics/groups per tenant."""
        from platform_sdk.broker import BrokerSettings, KafkaBroker

        settings = BrokerSettings(mode="kafka", tenant_id="acme-corp")
        broker = KafkaBroker(settings)
        assert broker.namespaced_topic("platform.requests") == "acme-corp.platform.requests"
        assert broker.namespaced_group("classify-group") == "acme-corp.classify-group"


# ---------------------------------------------------------------------------
# Phase 5: End-to-End Orchestration & Scaling
# ---------------------------------------------------------------------------

class TestPhase5OrchestrationAndScaling:
    """5.1 App Deployment Flow (zip -> inspect -> build -> deploy -> invoke)
    5.2 Dynamic Scaling Flow
    """

    def test_full_deployment_flow_with_invocation(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Complete end-to-end: zip -> inspect -> build -> deploy -> invoke orchestrator."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry, read_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=5, data_dir=tmp_path / "platform")

        # Step 1: inspect
        summary = master.inspect_artifact(artifact_path)
        assert summary["app_id"] == "inboxpilot"

        # Step 2: build
        artifact = master.build_artifact(artifact_path)
        build_id = artifact.build_id

        # Step 3: deploy
        deployment = asyncio.run(master.deploy(
            build_id=build_id,
            tenant_id="tenant-e2e",
        ))
        assert deployment["tenant_id"] == "tenant-e2e"

        # Step 4: invoke the orchestrator
        result = asyncio.run(master.invoke_entrypoint(
            tenant_id="tenant-e2e",
            payload={
                "sender": "bob@example.com",
                "subject": "Schedule meeting",
                "body": "Can we find a slot next week?",
            },
        ))
        assert "trace_id" in result
        assert "steps" in result
        assert len(result["steps"]) == 3  # classify -> fetch -> respond
        assert "final_response" in result

        reply = result["final_response"]["reply"]
        assert "2026-03-28 10:00" in reply, "Reply must include a calendar slot"

        step_names = [step["name"] for step in result["steps"]]
        assert step_names == ["classify", "fetch", "respond"]

        # Step 5: verify telemetry
        events = read_telemetry(tenant_id="tenant-e2e", root=tmp_path / "telemetry")
        event_services = {e.get("service") for e in events}
        assert "classify" in event_services
        assert "fetch" in event_services
        assert "respond" in event_services

        # Step 6: verify deployment files
        tenant_dir = tmp_path / "platform" / "deployments" / "tenant-e2e"
        assert (tenant_dir / "instances.yaml").exists()
        assert (tenant_dir / "pod.yaml").exists()
        assert (tenant_dir / "deployment.json").exists()

    def test_dynamic_scaling_distributes_across_workers(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Scale classify from 1 to 3 replicas, verify load distributes across workers."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry, read_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=3, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)
        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-scale"))

        # Scale classify to 3
        updated = asyncio.run(
            master.scale(tenant_id="tenant-scale", component_id="classify", replicas=3)
        )
        assert updated["instances"]["classify"] == 3

        clear_telemetry(tmp_path / "telemetry")

        # Send 18 requests to trigger load distribution
        for i in range(18):
            asyncio.run(master.invoke_entrypoint(
                tenant_id="tenant-scale",
                payload={
                    "sender": f"user{i}@example.com",
                    "subject": "meeting sync",
                    "body": "Can we meet?",
                },
            ))

        classify_events = read_telemetry(
            tenant_id="tenant-scale",
            service="classify",
            status="running",
            root=tmp_path / "telemetry",
        )
        active_nodes = {e["node_id"] for e in classify_events}
        assert len(active_nodes) >= 2, (
            f"Classify requests should be distributed across multiple workers; "
            f"only saw nodes: {active_nodes}"
        )

    def test_scale_down(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Scale a component down and verify replicas are reduced."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=3, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)
        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-sd"))

        asyncio.run(master.scale(tenant_id="tenant-sd", component_id="classify", replicas=3))
        status = master.status("tenant-sd")
        total_classify = sum(
            len(t.get("tenants", {}).get("tenant-sd", {}).get("components", {}).get("classify", []))
            for t in status["workers"]
        )
        assert total_classify == 3

        asyncio.run(master.scale(tenant_id="tenant-sd", component_id="classify", replicas=1))
        status = master.status("tenant-sd")
        total_classify = sum(
            len(t.get("tenants", {}).get("tenant-sd", {}).get("components", {}).get("classify", []))
            for t in status["workers"]
        )
        assert total_classify == 1

    def test_deployment_listing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """List deployments reflects all deployed tenants."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=2, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)

        assert master.list_deployments() == []

        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-list-1"))
        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-list-2"))

        deployments = master.list_deployments()
        tenant_ids = {d["tenant_id"] for d in deployments}
        assert tenant_ids == {"tenant-list-1", "tenant-list-2"}

    def test_master_status_includes_workers_and_telemetry(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Master status returns worker info and recent telemetry."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=3, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)
        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-st"))

        status = master.status("tenant-st")
        assert "deployments" in status
        assert "tenant-st" in status["deployments"]
        assert "workers" in status
        assert len(status["workers"]) == 3
        assert "telemetry" in status


# ---------------------------------------------------------------------------
# Phase 2+3 combined: RuntimeLoader dynamic class loading
# ---------------------------------------------------------------------------

class TestRuntimeLoader:
    """Verify RuntimeLoader can extract artifacts and instantiate components."""

    def test_extract_and_load_config(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")

        from platform_sdk.broker import LocalMockManager
        from platform_sdk.runtime import RuntimeLoader

        manager = LocalMockManager()
        loader = RuntimeLoader(
            node_id="test-node",
            tenant_id="tenant-rl",
            mock_manager=manager,
        )
        app_root = loader.extract_artifact(artifact_path, tmp_path / "extracted")
        assert (app_root / "config.yaml").exists()

        loader.add_app_root(app_root)
        config = loader.load_app(app_root / "config.yaml")
        assert config.app_id == "inboxpilot"

    def test_instantiate_component_dynamic(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """RuntimeLoader dynamically imports and instantiates SDK component classes."""
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from platform_sdk.broker import LocalMockManager
        from platform_sdk.runtime import RuntimeLoader
        from platform_sdk.base import BaseComponent

        manager = LocalMockManager()
        loader = RuntimeLoader(
            node_id="test-node",
            tenant_id="tenant-inst",
            mock_manager=manager,
        )
        app_root = loader.extract_artifact(artifact_path, tmp_path / "extracted")
        loader.add_app_root(app_root)
        config = loader.load_app(app_root / "config.yaml")

        classify_def = config.component_map()["classify"]
        instance = loader.instantiate_component(app_config=config, definition=classify_def)
        assert isinstance(instance, BaseComponent)
        assert instance.context.component_id == "classify"
        assert instance.context.tenant_id == "tenant-inst"
        assert instance.context.component_kind == "agent"


# ---------------------------------------------------------------------------
# FastAPI API surface tests (unit-level, no HTTP server needed)
# ---------------------------------------------------------------------------

class TestPlatformServiceAPI:
    """Test platform_service.py endpoint helpers and API surface."""

    def test_component_rows_formatting(self) -> None:
        from Platform.platform_service import _component_rows

        summary = {
            "components": [
                {
                    "component_id": "orchestrator",
                    "kind": "service",
                    "class_path": "x.OrchestratorService",
                    "expose_http": True,
                },
                {
                    "component_id": "classify",
                    "kind": "agent",
                    "class_path": "x.ClassifyAgent",
                },
            ]
        }
        rows = _component_rows(summary)
        assert len(rows) == 2
        assert rows[0]["id"] == "orchestrator"
        assert rows[0]["group"] == "service"
        assert rows[0]["expose_http"] is True
        assert rows[0]["instances"] is None
        assert rows[0]["instances_set_at_deploy"] is True
        assert rows[1]["instances_set_at_deploy"] is True

    def test_deployment_instances_formatting(self) -> None:
        from Platform.platform_service import _deployment_instances

        deployment = {
            "instances": {"classify": 3, "fetch": 1, "orchestrator": 0}
        }
        instances = _deployment_instances(deployment)
        ids = {i["id"] for i in instances}
        assert ids == {"classify", "fetch", "orchestrator"}

        classify = next(i for i in instances if i["id"] == "classify")
        assert classify["replicas"] == 3
        assert classify["status"] == "running"

        orch = next(i for i in instances if i["id"] == "orchestrator")
        assert orch["status"] == "stopped"


# ---------------------------------------------------------------------------
# Email classification end-to-end (all categories)
# ---------------------------------------------------------------------------

class TestEmailClassification:
    """Verify classify agent correctly categorizes different email types."""

    def _run_classify(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, email: dict) -> str:
        monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path / "telemetry"))
        from platform_sdk.telemetry import clear_telemetry
        clear_telemetry(tmp_path / "telemetry")

        artifact_path = _zip_app(APP_ROOT, tmp_path / "app.zip")
        from Platform.master_node import MasterNode
        master = MasterNode(worker_count=1, data_dir=tmp_path / "platform")
        artifact = master.build_artifact(artifact_path)
        asyncio.run(master.deploy(build_id=artifact.build_id, tenant_id="tenant-cls"))

        result = asyncio.run(master.invoke_entrypoint(
            tenant_id="tenant-cls",
            payload=email,
        ))
        return result["steps"][0]["output"]["data"]["category"]

    def test_meeting_classification(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        category = self._run_classify(tmp_path, monkeypatch, {
            "sender": "test@example.com",
            "subject": "Schedule a meeting",
            "body": "Let's meet tomorrow",
        })
        assert category == "meeting"

    def test_billing_classification(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        category = self._run_classify(tmp_path, monkeypatch, {
            "sender": "test@example.com",
            "subject": "Invoice #1234",
            "body": "Please process this payment",
        })
        assert category == "billing"

    def test_general_classification(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        category = self._run_classify(tmp_path, monkeypatch, {
            "sender": "test@example.com",
            "subject": "Hello there",
            "body": "Just wanted to say hi",
        })
        assert category == "general"
