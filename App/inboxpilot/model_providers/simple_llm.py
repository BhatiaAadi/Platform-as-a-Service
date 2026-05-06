from __future__ import annotations

import os
from typing import Any

from inboxpilot.config_loader import load_config
from inboxpilot.model_providers.base import BaseModelProvider


class SimpleLLMModel(BaseModelProvider):
    name = "groq-llm"

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        config = config or load_config()
        configured = config.get("model", {}).get("model_name")
        self._model_name = os.getenv("GROQ_MODEL") or str(configured or "").strip()

    def _resolve_api_key(self) -> str | None:
        from_env = os.getenv("GROQ_API_KEY")
        if from_env:
            return from_env
        return None

    @staticmethod
    def _fallback_from_context(context: dict[str, Any]) -> str:
        sender = str(context.get("sender", "there")).strip() or "there"
        subject = str(context.get("subject", "")).strip()
        slots = context.get("slots", [])
        if not isinstance(slots, list):
            slots = []
        preferred_slot = str(slots[0]) if slots else "2026-03-28 10:00"
        return (
            f"Hi {sender},\n\n"
            f"Thanks for your message about '{subject}'. I am available at {preferred_slot}. "
            "Please let me know if that slot works for you.\n\n"
            "Best,\nInboxPilot"
        )

    def generate(self, prompt: str, *, context: dict[str, Any] | None = None) -> str:
        api_key = self._resolve_api_key()
        if not api_key or not self._model_name:
            return self._fallback_from_context(context or {})

        from langchain_groq import ChatGroq

        llm = ChatGroq(api_key=api_key, model=self._model_name, temperature=0)
        result = llm.invoke(prompt)
        content = result.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(item) for item in content)
        return str(content)
