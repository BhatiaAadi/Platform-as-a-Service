from __future__ import annotations

import os
import importlib
from abc import ABC, abstractmethod
from typing import Any

from inboxpilot.config_loader import load_config
from inboxpilot.models import AgentRequest, AgentResponse
from inboxpilot.platform_kafka import KafkaInterfaceClient, load_kafka_interface_config


class BaseAgent(ABC):
    name: str

    def __init__(self) -> None:
        self._config = load_config()
        self._platform = KafkaInterfaceClient(load_kafka_interface_config(self._config))

    def _resolve_groq_key(self) -> str:
        from_env = os.getenv("GROQ_API_KEY")
        if from_env:
            return from_env
        raise RuntimeError("Missing GROQ_API_KEY environment variable")

    async def start(self) -> None:
        await self._platform.start()

    async def stop(self) -> None:
        await self._platform.stop()

    def _build_model(self) -> Any:
        module = importlib.import_module("langchain_groq")
        ChatGroq = getattr(module, "ChatGroq")

        configured = self._config.get("model", {}).get("model_name")
        model_name = os.getenv("GROQ_MODEL") or str(configured or "").strip()
        if not model_name:
            raise RuntimeError("Missing model name; set GROQ_MODEL or config model.model_name")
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
                calls.append(
                    {
                        "tool": str(tool_name),
                        "output": self._coerce_message_content(getattr(message, "content", "")),
                    }
                )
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
