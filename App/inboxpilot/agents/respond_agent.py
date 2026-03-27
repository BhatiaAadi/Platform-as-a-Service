from __future__ import annotations

import json
from typing import Any

from a2a.client import A2AClient
from inboxpilot.agents.base import BaseAgent
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import AgentRequest, AgentResponse, ToolRequest
from inboxpilot.service_registry import resolve_component_url


class RespondAgent(BaseAgent):
    name = "respond"
    _logger = get_logger("agents.respond")

    @staticmethod
    def _strict_slot_instruction(slots: list[str]) -> str:
        slot_lines = "\n".join(f"- {slot}" for slot in slots)
        return (
            "You must include at least one exact slot string from the list below in the email body.\n"
            "Do not reformat dates/times. Use exact text.\n"
            f"Allowed slots:\n{slot_lines}\n"
        )

    def __init__(self) -> None:
        super().__init__()
        self._client = A2AClient()
 
    async def _run_calendar(self, trace_id: str) -> dict[str, Any]:
        tool_base = resolve_component_url(self._config, "tools", "calendar")
        tool_payload = ToolRequest(trace_id=trace_id, payload={}).model_dump()
        tool_response = await self._client.post_json(f"{tool_base}/run", tool_payload)
        return tool_response.get("result", {})

    async def _run_draft(self, trace_id: str, prompt: str) -> dict[str, Any]:
        tool_base = resolve_component_url(self._config, "tools", "draft")
        tool_payload = ToolRequest(trace_id=trace_id, payload={"prompt": prompt}).model_dump()
        tool_response = await self._client.post_json(f"{tool_base}/run", tool_payload)
        return tool_response.get("result", {})

    def _compose_draft_prompt(self, request: AgentRequest, slots: list[str]) -> str:
        return (
            "Write a concise, polished scheduling reply email.\n"
            f"Sender: {request.email.sender}\n"
            f"Subject: {request.email.subject}\n"
            f"Body: {request.email.body}\n"
            f"Category: {request.context.get('category', 'unknown')}\n"
            f"Thread: {request.context.get('thread', {})}\n\n"
            f"{self._strict_slot_instruction(slots)}\n"
            "Ask the recipient to pick one of these available slots."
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
        self._logger.info("Respond run start trace_id=%s", request.trace_id)
        tool_calls: list[dict[str, Any]] = []

        calendar_output = await self._run_calendar(request.trace_id)
        tool_calls.append({"tool": "calendar", "output": json.dumps(calendar_output)})
        slots = calendar_output.get("available_slots", []) if isinstance(calendar_output, dict) else []
        if not isinstance(slots, list):
            slots = []
        self._logger.info("Respond tool output trace_id=%s slots_count=%s", request.trace_id, len(slots))

        if not slots:
            raise RuntimeError("Calendar tool returned no available_slots")

        draft_prompt = self._compose_draft_prompt(request, [str(slot) for slot in slots])
        draft_output = await self._run_draft(request.trace_id, draft_prompt)
        tool_calls.append({"tool": "draft", "output": json.dumps(draft_output)})

        reply = str(draft_output.get("draft", "")).strip()
        if not reply:
            raise RuntimeError("Draft tool did not return reply text")

        if not self._has_any_slot(reply, slots):
            raise RuntimeError("Draft reply does not include any calendar slot")

        self._logger.info("Respond run success trace_id=%s", request.trace_id)

        return AgentResponse(
            trace_id=request.trace_id,
            agent=self.name,
            data={"reply": reply},
            tool_calls=tool_calls,
        )
