from __future__ import annotations

from typing import Any

from inboxpilot.tools.base import BaseTool


class ImapTool(BaseTool):
    name = "imap"

    def run(self, payload: dict[str, Any]) -> dict[str, Any]:
        subject = payload.get("subject", "(no subject)")
        return {
            "thread_summary": f"Thread summary for '{subject}' with 2 prior messages."
        }
