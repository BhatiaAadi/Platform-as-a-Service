from __future__ import annotations

import os
from langchain_groq import ChatGroq

from inboxpilot.config_loader import load_config
from inboxpilot.model_providers.base import BaseModelProvider


class SimpleLLMModel(BaseModelProvider):
    name = "groq-llm"

    def __init__(self) -> None:
        config = load_config()
        configured = config.get("model", {}).get("model_name")
        self._model_name = os.getenv("GROQ_MODEL") or str(configured or "").strip()
        if not self._model_name:
            raise RuntimeError("Missing model name; set GROQ_MODEL or config model.model_name")

    def _resolve_api_key(self) -> str:
        from_env = os.getenv("GROQ_API_KEY")
        if from_env:
            return from_env
        raise RuntimeError("Missing GROQ_API_KEY environment variable")

    def generate(self, prompt: str) -> str:
        llm = ChatGroq(api_key=self._resolve_api_key(), model=self._model_name, temperature=0)
        result = llm.invoke(prompt)
        content = result.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(item) for item in content)
        return str(content)
