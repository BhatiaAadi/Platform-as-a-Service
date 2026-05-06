from __future__ import annotations

from typing import Any

from platform_sdk import BaseService


class EchoService(BaseService):
    async def handle(self, trace_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"trace_id": trace_id, "echo": payload}
