from __future__ import annotations

from inboxpilot.agents.base import BaseAgent
from inboxpilot.models import AgentRequest, AgentResponse


class ClassifyAgent(BaseAgent):
    name = "classify"

    async def run(self, request: AgentRequest) -> AgentResponse:
        body = request.email.body.lower()
        subject = request.email.subject.lower()
        if "meeting" in body or "schedule" in subject:
            category = "meeting"
        elif "invoice" in body or "payment" in subject:
            category = "billing"
        else:
            category = "general"
        return AgentResponse(
            trace_id=request.trace_id,
            agent=self.name,
            data={"category": category},
            tool_calls=[],
        )
