from __future__ import annotations

from Platform.observability.platform_monitor import _format_line
from platform_sdk.state_store import NamespacedStateStore
from platform_sdk.telemetry import clear_telemetry, emit_telemetry, read_telemetry


def test_telemetry_hub_and_monitor_filters(tmp_path) -> None:
    clear_telemetry(tmp_path)
    emit_telemetry(
        component_type="Master",
        tenant_id="tenant-a",
        node_id="master",
        service="deploy",
        message="deploy started",
        status="info",
        root=tmp_path,
    )
    emit_telemetry(
        component_type="Worker",
        tenant_id="tenant-a",
        node_id="worker-1",
        service="classify",
        message="message handled",
        status="ok",
        payload={"count": 1},
        root=tmp_path,
    )
    emit_telemetry(
        component_type="Worker",
        tenant_id="tenant-b",
        node_id="worker-2",
        service="classify",
        message="message handled",
        status="ok",
        root=tmp_path,
    )

    tenant_a_events = read_telemetry(tenant_id="tenant-a", root=tmp_path)
    assert len(tenant_a_events) == 2
    assert tenant_a_events[0]["component_type"] == "Master"
    assert tenant_a_events[1]["node_id"] == "worker-1"
    assert "tenant=tenant-a" in _format_line(tenant_a_events[1])


def test_namespaced_state_store_isolation(tmp_path) -> None:
    store_a = NamespacedStateStore("tenant-a", root=tmp_path)
    store_b = NamespacedStateStore("tenant-b", root=tmp_path)

    store_a.write("memory", {"value": "A"})
    store_b.write("memory", {"value": "B"})

    assert store_a.read("memory") == {"value": "A"}
    assert store_b.read("memory") == {"value": "B"}
    assert store_a.namespace_name("memory") == "tenant-a.memory"
