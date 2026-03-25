from __future__ import annotations

from inboxpilot.agents.base import BaseAgent
from inboxpilot.models import AgentRequest, AgentResponse, ToolRequest
from inboxpilot.config_loader import load_config, resolve_service_url
from a2a.client import A2AClient


class RespondAgent(BaseAgent):
    name = "respond"

    def __init__(self) -> None:
        self._config = load_config()
        self._client = A2AClient()

    async def run(self, request: AgentRequest) -> AgentResponse:
        calendar_base = resolve_service_url(self._config["tools"]["calendar"], 8011)
        calendar_url = f"{calendar_base}/run"
        calendar_payload = ToolRequest(
            trace_id=request.trace_id,
            payload={},
        ).model_dump()
        calendar_response = await self._client.post_json(calendar_url, calendar_payload)

        prompt = (
            f"Email from {request.email.sender}: {request.email.subject}. "
            f"Body: {request.email.body}. "
            f"Category: {request.context.get('category')}. "
            f"Thread: {request.context.get('thread')}. "
            f"Slots: {calendar_response.get('result', {}).get('available_slots')}"
        )

        draft_base = resolve_service_url(self._config["tools"]["draft"], 8013)
        draft_url = f"{draft_base}/run"
        draft_payload = ToolRequest(
            trace_id=request.trace_id,
            payload={"prompt": prompt},
        ).model_dump()
        draft_response = await self._client.post_json(draft_url, draft_payload)

        return AgentResponse(
            trace_id=request.trace_id,
            agent=self.name,
            data={"reply": draft_response.get("result", {}).get("draft", "")},
            tool_calls=[
                {"tool": "calendar", "output": calendar_response.get("result", {})},
                {"tool": "draft", "output": draft_response.get("result", {})},
            ],
        )
