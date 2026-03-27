from __future__ import annotations

import os
from typing import Any

import httpx
from langchain_groq import ChatGroq

from inboxpilot.config_loader import load_config, resolve_service_url
from inboxpilot.model_providers.base import BaseModelProvider


class SimpleLLMModel(BaseModelProvider):
    name = "groq-llm"

    def __init__(self) -> None:
        self._model_name = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
        self._api_service_url = self._resolve_api_service_url()

    def _resolve_api_service_url(self) -> str:
        env_url = os.getenv("GET_GROQ_API_URL")
        if env_url:
            return env_url

        config = load_config()
        default_url = str(
            config.get("secrets", {}).get("groq_api_service_url", "http://get-groq-api/run")
        )

        for name in ("GET_GROQ_API_SERVICE_PORT", "GET_GROQ_API_PORT"):
            raw = os.getenv(name)
            if not raw:
                continue
            try:
                return resolve_service_url(default_url, int(raw))
            except ValueError:
                continue

        return default_url

    def _extract_key(self, payload: dict[str, Any]) -> str | None:
        direct = payload.get("api_key") or payload.get("groq_api_key") or payload.get("key")
        if direct:
            return str(direct)
        nested = payload.get("data")
        if isinstance(nested, dict):
            nested_key = nested.get("api_key") or nested.get("groq_api_key") or nested.get("key")
            if nested_key:
                return str(nested_key)
        return None

    def _resolve_api_key(self) -> str:
        from_env = os.getenv("GROQ_API_KEY")
        if from_env:
            return from_env

        response = httpx.get(self._api_service_url, timeout=8.0)
        response.raise_for_status()
        payload = response.json() if response.content else {}
        if not isinstance(payload, dict):
            raise RuntimeError("Get Groq API service returned a non-JSON object")

        api_key = self._extract_key(payload)
        if not api_key:
            raise RuntimeError("Get Groq API service response does not contain a Groq API key")
        return api_key

    def generate(self, prompt: str) -> str:
        llm = ChatGroq(api_key=self._resolve_api_key(), model=self._model_name, temperature=0)
        result = llm.invoke(prompt)
        content = result.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(item) for item in content)
        return str(content)
