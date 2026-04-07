from __future__ import annotations

import os

from langchain_groq import ChatGroq

from inboxpilot.config_loader import load_config
from inboxpilot.model_providers.base import BaseModelProvider


class SimpleLLMModel(BaseModelProvider):
    """Groq-backed LLM model provider.

    The Groq API key is read from the ``GROQ_API_KEY`` environment variable
    which every service sets at startup (either from a Docker secret or by
    calling the get_groq_api Kafka service).  No HTTP calls are made here.
    """

    name = "groq-llm"

    def __init__(self) -> None:
        config = load_config()
        configured = config.get("model", {}).get("model_name")
        self._model_name = os.getenv("GROQ_MODEL") or str(configured or "").strip()
        if not self._model_name:
            raise RuntimeError(
                "Missing model name; set GROQ_MODEL or config.model.model_name"
            )

    def _api_key(self) -> str:
        key = os.getenv("GROQ_API_KEY")
        if not key:
            raise RuntimeError(
                "GROQ_API_KEY is not set.  Services must populate this env var "
                "at startup (e.g. via the get_groq_api Kafka service)."
            )
        return key

    def generate(self, prompt: str) -> str:
        llm = ChatGroq(api_key=self._api_key(), model=self._model_name, temperature=0)
        result = llm.invoke(prompt)
        content = result.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(item) for item in content)
        return str(content)
