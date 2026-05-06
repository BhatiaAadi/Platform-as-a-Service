from __future__ import annotations

import os
from typing import Any

from platform_sdk import BaseAgent as SDKBaseAgent


class BaseAgent(SDKBaseAgent):
    @property
    def config(self) -> dict[str, Any]:
        return self.context.app_config

    def _resolve_groq_key(self) -> str | None:
        from_env = os.getenv("GROQ_API_KEY")
        if from_env:
            return from_env
        return None
