from __future__ import annotations

from typing import Any

from inboxpilot.agents.base import BaseAgent


class RespondAgent(BaseAgent):
    @staticmethod
    def _strict_slot_instruction(slots: list[str]) -> str:
        slot_lines = "\n".join(f"- {slot}" for slot in slots)
        return (
            "You must include at least one exact slot string from the list below in the email body.\n"
            "Do not reformat dates/times. Use exact text.\n"
            f"Allowed slots:\n{slot_lines}\n"
        )

    async def _run_calendar(self, trace_id: str) -> dict[str, object]:
        tool_response = await self.call_tool("calendar", trace_id, {})
        return tool_response.get("result", {})

    async def _run_draft(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        tool_response = await self.call_tool("draft", trace_id, payload)
        return tool_response.get("result", {})

    def _compose_draft_payload(self, payload: dict[str, object], slots: list[str]) -> dict[str, object]:
        email = payload.get("email", {})
        context = payload.get("context", {})
        if not isinstance(email, dict):
            email = {}
        if not isinstance(context, dict):
            context = {}
        return (
            {
                "sender": str(email.get("sender", "")),
                "subject": str(email.get("subject", "")),
                "body": str(email.get("body", "")),
                "category": str(context.get("category", "unknown")),
                "thread": context.get("thread", {}),
                "slots": slots,
                "instruction": self._strict_slot_instruction(slots),
            }
        )

    @staticmethod
    def _has_any_slot(reply: str, slots: list[str]) -> bool:
        if not reply or not slots:
            return False
        return any(slot in reply for slot in slots)

    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        tool_calls: list[dict[str, Any]] = []

        calendar_output = await self._run_calendar(trace_id)
        tool_calls.append({"tool": "calendar", "output": calendar_output})
        slots = calendar_output.get("available_slots", []) if isinstance(calendar_output, dict) else []
        if not isinstance(slots, list):
            slots = []

        if not slots:
            raise RuntimeError("Calendar tool returned no available_slots")

        draft_payload = self._compose_draft_payload(payload, [str(slot) for slot in slots])
        draft_output = await self._run_draft(trace_id, draft_payload)
        tool_calls.append({"tool": "draft", "output": draft_output})

        reply = str(draft_output.get("draft", "")).strip()
        if not reply:
            raise RuntimeError("Draft tool did not return reply text")

        if not self._has_any_slot(reply, slots):
            raise RuntimeError("Draft reply does not include any calendar slot")

        return {
            "trace_id": trace_id,
            "agent": "respond",
            "data": {"reply": reply},
            "tool_calls": tool_calls,
        }
