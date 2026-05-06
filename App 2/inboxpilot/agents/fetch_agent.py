from __future__ import annotations

from inboxpilot.agents.base import BaseAgent


class FetchAgent(BaseAgent):
    async def handle(self, trace_id: str, payload: dict[str, object]) -> dict[str, object]:
        email = payload.get("email", {})
        if not isinstance(email, dict):
            email = {}
        tool_response = await self.call_tool(
            "imap",
            trace_id,
            {"subject": str(email.get("subject", ""))},
        )
        thread = tool_response.get("result", {})
        if not isinstance(thread, dict):
            thread = {"thread_summary": str(thread)}
        return {
            "trace_id": trace_id,
            "agent": "fetch",
            "data": {"thread": thread},
            "tool_calls": [{"tool": "imap", "output": thread}],
        }
