from __future__ import annotations

import os
import importlib
from abc import ABC, abstractmethod
from typing import Any

import httpx

from inboxpilot.config_loader import load_config, resolve_service_url
from inboxpilot.models import AgentRequest, AgentResponse
from a2a.kafka_rpc import KafkaRPC


class BaseAgent(ABC):
    name: str

    def __init__(self) -> None:
        self._config = load_config()
        self._api_service_url = self._resolve_api_service_url()
        self._rpc: KafkaRPC | None = None

    def set_rpc(self, rpc: KafkaRPC) -> None:
        self._rpc = rpc

    def _resolve_api_service_url(self) -> str:
        env_url = os.getenv("GET_GROQ_API_URL")
        if env_url:
            return env_url

        secrets_cfg = self._config.get("secrets", {})
        base = secrets_cfg.get("groq_api_service_url") if isinstance(secrets_cfg, dict) else None
        if not isinstance(base, str) or not base.strip():
            raise RuntimeError("Missing required config: secrets.groq_api_service_url")

        for name in ("GET_GROQ_API_SERVICE_PORT", "GET_GROQ_API_PORT"):
            raw = os.getenv(name)
            if not raw:
                continue
            try:
                return resolve_service_url(base, int(raw))
            except ValueError:
                continue
        return base

    def _extract_groq_key(self, payload: dict[str, Any]) -> str | None:
        direct = payload.get("api_key") or payload.get("groq_api_key") or payload.get("key")
        if direct:
            return str(direct)
        nested = payload.get("data")
        if isinstance(nested, dict):
            nested_key = nested.get("api_key") or nested.get("groq_api_key") or nested.get("key")
            if nested_key:
                return str(nested_key)
        return None

    def _resolve_groq_key(self) -> str:
        from_env = os.getenv("GROQ_API_KEY")
        if from_env:
            return from_env

        response = httpx.get(self._api_service_url, timeout=8.0)
        response.raise_for_status()
        payload = response.json() if response.content else {}
        if not isinstance(payload, dict):
            raise RuntimeError("Get Groq API service returned a non-JSON object")

        key = self._extract_groq_key(payload)
        if not key:
            raise RuntimeError("Get Groq API service response does not contain a Groq API key")
        return key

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
