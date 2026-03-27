from __future__ import annotations

from typing import Any

from inboxpilot.model_providers.simple_llm import SimpleLLMModel
from inboxpilot.tools.base import BaseTool


class DraftTool(BaseTool):
    name = "draft"

    def __init__(self) -> None:
        self._model = SimpleLLMModel()

    def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        prompt = payload.get("prompt", "")
        response = self._model.generate(prompt)
        return {"draft": response}
