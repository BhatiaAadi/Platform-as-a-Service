from __future__ import annotations

from inboxpilot.tools.base import BaseTool


class CalendarTool(BaseTool):
    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        return {
            "trace_id": trace_id,
            "tool": "calendar",
            "result": {
            "available_slots": [
                "2026-03-28 10:00",
                "2026-03-28 14:30",
                "2026-03-29 09:00",
            ]
            },
        }
