from __future__ import annotations

from inboxpilot.model_providers.simple_llm import SimpleLLMModel
from inboxpilot.tools.base import BaseTool


class DraftTool(BaseTool):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._model = SimpleLLMModel(self.context.app_config)

    @staticmethod
    def _fallback_reply(payload: dict[str, object]) -> str:
        sender = str(payload.get("sender", "there")).strip() or "there"
        subject = str(payload.get("subject", "")).strip()
        category = str(payload.get("category", "general")).strip()
        slots = payload.get("slots", [])
        if not isinstance(slots, list):
            slots = []
        preferred_slot = str(slots[0]) if slots else "2026-03-28 10:00"
        opener = "Thanks for your note." if category == "general" else "Thanks for reaching out."
        return (
            f"Hi {sender},\n\n"
            f"{opener} Regarding '{subject}', I can meet at {preferred_slot}. "
            "Please let me know if that works for you.\n\n"
            "Best,\nInboxPilot"
        )

    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        response = self._model.generate("", context=payload)
        if not response:
            response = self._fallback_reply(payload)
        return {
            "trace_id": trace_id,
            "tool": "draft",
            "result": {"draft": response},
        }
