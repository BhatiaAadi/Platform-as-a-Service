from __future__ import annotations

import os

from inboxpilot.agents.base import BaseAgent
from inboxpilot.models import AgentRequest, AgentResponse, ToolRequest
from inboxpilot.config_loader import load_config, resolve_service_url
from a2a.client import A2AClient


class FetchAgent(BaseAgent):
    name = "fetch"

    def __init__(self) -> None:
        self._config = load_config()
        self._client = A2AClient()

    async def run(self, request: AgentRequest) -> AgentResponse:
        imap_port = int(os.environ["IMAP_TOOL_PORT"])
        tool_base = resolve_service_url(self._config["tools"]["imap"], imap_port)
        tool_url = f"{tool_base}/run"
        tool_payload = ToolRequest(
            trace_id=request.trace_id,
            payload={"subject": request.email.subject},
        ).model_dump()
        tool_response = await self._client.post_json(tool_url, tool_payload)
        return AgentResponse(
            trace_id=request.trace_id,
            agent=self.name,
            data={"thread": tool_response.get("result", {})},
            tool_calls=[{"tool": "imap", "output": tool_response.get("result", {})}],
        )
