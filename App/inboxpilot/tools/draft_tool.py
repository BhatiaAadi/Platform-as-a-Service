from __future__ import annotations

import re
from typing import Any

from inboxpilot.model_providers.simple_llm import SimpleLLMModel
from inboxpilot.tools.base import BaseTool


class DraftTool(BaseTool):
    name = "draft"

    def __init__(self) -> None:
        self._model = SimpleLLMModel()

    @staticmethod
    def _extract_slots(prompt: str) -> list[str]:
        seen: list[str] = []
        for slot in re.findall(r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}", prompt):
            if slot not in seen:
                seen.append(slot)
        return seen

    def _fallback_draft(self, prompt: str) -> str:
        slots = self._extract_slots(prompt)
        if slots:
            slots_text = ", ".join(slots[:3])
            return (
                "Thanks for reaching out. I would be happy to schedule a demo next week. "
                f"Here are a few available times: {slots_text}. "
                "Let me know which option works best for you."
            )
        return (
            "Thanks for your message. I would be happy to schedule a demo next week. "
            "Please share a few preferred times and I will confirm one right away."
        )

    def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        prompt = payload.get("prompt", "")
        try:
            response = self._model.generate(prompt)
        except Exception:
            response = self._fallback_draft(prompt)
        return {"draft": response}
