from __future__ import annotations

from inboxpilot.agents.base import BaseAgent


class ClassifyAgent(BaseAgent):
    @staticmethod
    def _normalize_label(subject: str, body: str) -> str:
        text = f"{subject} {body}".strip().lower()
        if any(token in text for token in ("meeting", "schedule", "availability", "calendar", "slot")):
            return "meeting"
        if any(token in text for token in ("billing", "invoice", "payment", "refund", "receipt")):
            return "billing"
        return "general"

    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        email = payload.get("email", {})
        if not isinstance(email, dict):
            email = {}
        category = self._normalize_label(
            str(email.get("subject", "")),
            str(email.get("body", "")),
        )
        return {
            "trace_id": trace_id,
            "agent": "classify",
            "data": {"category": category},
            "tool_calls": [],
        }
