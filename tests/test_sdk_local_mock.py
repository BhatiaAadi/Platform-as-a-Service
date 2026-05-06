from __future__ import annotations

import asyncio

from platform_sdk import BaseTool, BrokerClient, BrokerSettings, ComponentContext, get_local_mock_manager
from platform_sdk.telemetry import clear_telemetry, read_telemetry


class EchoTool(BaseTool):
    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        return {
            "trace_id": trace_id,
            "tool": "echo",
            "result": {"echo": payload.get("value"), "instance": self.context.instance_id},
        }


def test_local_mock_round_robin_and_namespacing(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PLATFORM_TELEMETRY_DIR", str(tmp_path))
    clear_telemetry(tmp_path)
    manager = get_local_mock_manager()
    tenant_id = "tenant-local"

    async def scenario() -> None:
        instances = []
        for suffix in ("1", "2"):
            tool = EchoTool(
                context=ComponentContext(
                    tenant_id=tenant_id,
                    node_id=f"worker-{suffix}",
                    component_id="echo",
                    instance_id=f"echo-{suffix}",
                    component_kind="tool",
                ),
                mock_manager=manager,
            )
            await tool.start()
            instances.append(tool)

        client = BrokerClient(BrokerSettings(mode="local_mock", tenant_id=tenant_id), mock_manager=manager)
        first = await client.call_tool("echo", "trace-1", {"value": "one"})
        second = await client.call_tool("echo", "trace-2", {"value": "two"})

        assert first["result"]["instance"] == "echo-1"
        assert second["result"]["instance"] == "echo-2"

        for instance in reversed(instances):
            await instance.stop()

    asyncio.run(scenario())

    events = read_telemetry(root=tmp_path)
    settings = BrokerSettings(mode="kafka", tenant_id="tenant-local")
    assert settings.namespaced_topic("orchestrator.events") == "tenant-local.orchestrator.events"
    assert settings.namespaced_group("workers") == "tenant-local.workers"
    assert any(item["component_type"] == "Tool" for item in events)
