from __future__ import annotations

from inboxpilot.model_providers.base import BaseModelProvider


class SimpleLLMModel(BaseModelProvider):
    name = "simple-llm"

    def generate(self, prompt: str) -> str:
        return (
            "Thanks for reaching out. I reviewed the details and can help. "
            f"Summary: {prompt.strip()}"
        )
