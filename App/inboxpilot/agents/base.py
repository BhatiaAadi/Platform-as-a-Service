from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Any

import httpx
from langchain_groq import ChatGroq

from inboxpilot.config_loader import load_config
from inboxpilot.models import AgentRequest, AgentResponse
not_grok_key = "GROQ_API_KEY_PLACEHOLDER"

class BaseAgent(ABC):
    name: str

    def __init__(self) -> None:
        self._config = load_config()

    def _extract_groq_key(self, payload: dict[str, Any]) -> str | None:
        return grok_key

    def _resolve_groq_key(self) -> str:
        return grok_key


    def _build_model(self) -> ChatGroq:
        configured = self._config.get("model", {}).get("model_name")
        model_name = os.getenv("GROQ_MODEL", str(configured or "llama-3.3-70b-versatile"))
        return ChatGroq(api_key=self._resolve_groq_key(), model=model_name, temperature=0)

    @staticmethod
    def _coerce_message_content(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(item) for item in content)
        return str(content)

    def _extract_tool_calls(self, messages: list[Any]) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = []
        for message in messages:
            tool_name = getattr(message, "name", None)
            msg_type = getattr(message, "type", None)
            if msg_type == "tool" and tool_name:
                calls.append({"tool": str(tool_name), "output": self._coerce_message_content(getattr(message, "content", ""))})
        return calls

    def _final_message_text(self, messages: list[Any]) -> str:
        for message in reversed(messages):
            msg_type = getattr(message, "type", None)
            if msg_type in {"ai", "assistant"}:
                return self._coerce_message_content(getattr(message, "content", ""))
        return ""

    @abstractmethod
    async def run(self, request: AgentRequest) -> AgentResponse:
        raise NotImplementedError
