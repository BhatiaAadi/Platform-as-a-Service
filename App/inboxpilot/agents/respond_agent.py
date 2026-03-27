from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

from a2a.client import A2AClient
from inboxpilot.agents.base import BaseAgent
from inboxpilot.config_loader import load_config
from inboxpilot.models import AgentRequest, AgentResponse, ToolRequest
from inboxpilot.service_registry import resolve_component_url


class RespondAgent(BaseAgent):
    name = "respond"

    def __init__(self) -> None:
        self._config = load_config()
        self._client = A2AClient()
        model = self._build_model()

        @tool("calendar")
        async def calendar(_: str = "") -> str:
            """Fetch available calendar slots for scheduling."""
            tool_base = resolve_component_url(self._config, "tools", "calendar")
            tool_payload = ToolRequest(trace_id="graph", payload={}).model_dump()
            tool_response = await self._client.post_json(f"{tool_base}/run", tool_payload)
            return json.dumps(tool_response.get("result", {}))

        @tool("draft")
        async def draft(prompt: str) -> str:
            """Generate a polished reply email from context."""
            tool_base = resolve_component_url(self._config, "tools", "draft")
            tool_payload = ToolRequest(trace_id="graph", payload={"prompt": prompt}).model_dump()
            tool_response = await self._client.post_json(f"{tool_base}/run", tool_payload)
            return json.dumps(tool_response.get("result", {}))

        self._graph = create_react_agent(
            model,
            tools=[calendar, draft],
            messages_modifier=(
                "You create outbound email replies. First call calendar once. Then call draft once with a "
                "complete prompt containing sender, subject, body, category, thread context, and available slots. "
                "Return a concise final confirmation after tools run."
            ),
        )

    @staticmethod
    def _tool_output(tool_calls: list[dict[str, Any]], tool_name: str) -> dict[str, Any]:
        for call in reversed(tool_calls):
            if call.get("tool") != tool_name:
                continue
            output = call.get("output")
            if isinstance(output, dict):
                return output
            if isinstance(output, str):
                try:
                    parsed = json.loads(output)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    return {"value": output}
        return {}

    @staticmethod
    def _has_any_slot(reply: str, slots: list[str]) -> bool:
        if not reply or not slots:
            return False
        return any(slot in reply for slot in slots)

    async def run(self, request: AgentRequest) -> AgentResponse:
        prompt = (
            f"Sender: {request.email.sender}\n"
            f"Subject: {request.email.subject}\n"
            f"Body: {request.email.body}\n"
            f"Category: {request.context.get('category', 'unknown')}\n"
            f"Thread: {request.context.get('thread', {})}"
        )
        result = await self._graph.ainvoke({"messages": [("user", prompt)]})
        messages = result.get("messages", [])
        tool_calls = self._extract_tool_calls(messages)

        calendar_output = self._tool_output(tool_calls, "calendar")
        slots = calendar_output.get("available_slots", []) if isinstance(calendar_output, dict) else []
        if not isinstance(slots, list):
            slots = []

        draft_output = self._tool_output(tool_calls, "draft")
        reply = str(draft_output.get("draft", "")).strip()
        if not reply:
            raise RuntimeError("Draft tool did not return reply text")

        if not slots:
            raise RuntimeError("Calendar tool returned no available_slots")

        if not self._has_any_slot(reply, slots):
            raise RuntimeError("Draft reply does not include any calendar slot")

        return AgentResponse(
            trace_id=request.trace_id,
            agent=self.name,
            data={"reply": reply},
            tool_calls=tool_calls,
        )
