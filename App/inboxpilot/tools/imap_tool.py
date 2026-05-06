from __future__ import annotations

from inboxpilot.tools.base import BaseTool


class ImapTool(BaseTool):
    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        subject = payload.get("subject", "(no subject)")
        return {
            "trace_id": trace_id,
            "tool": "imap",
            "result": {
                "thread_summary": f"Thread summary for '{subject}' with 2 prior messages."
            },
        }
