from __future__ import annotations

from inboxpilot.orchestrator import Orchestrator
from platform_sdk import BaseService


class OrchestratorService(BaseService):
    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        orchestrator = Orchestrator(self._broker)
        return await orchestrator.run(dict(payload))
