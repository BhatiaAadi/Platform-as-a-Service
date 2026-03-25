from __future__ import annotations

from typing import Any

from inboxpilot.tools.base import BaseTool


class CalendarTool(BaseTool):
    name = "calendar"

    def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "available_slots": [
                "2026-03-28 10:00",
                "2026-03-28 14:30",
                "2026-03-29 09:00",
            ]
        }
