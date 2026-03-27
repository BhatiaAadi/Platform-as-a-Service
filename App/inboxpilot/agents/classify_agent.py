from __future__ import annotations

from langgraph.prebuilt import create_react_agent

from inboxpilot.agents.base import BaseAgent
from inboxpilot.models import AgentRequest, AgentResponse


class ClassifyAgent(BaseAgent):
    name = "classify"

    def __init__(self) -> None:
        super().__init__()
        model = self._build_model()
        self._graph = create_react_agent(
            model,
            tools=[],
            messages_modifier=(
                "You classify inbound emails into one label only: meeting, billing, or general. "
                "Respond with exactly one lowercase label and no extra text."
            ),
        )

    @staticmethod
    def _normalize_label(value: str) -> str:
        text = value.strip().lower()
        if text in {"meeting", "billing", "general"}:
            return text
        if "meeting" in text:
            return "meeting"
        if "billing" in text or "invoice" in text or "payment" in text:
            return "billing"
        return "general"

    async def run(self, request: AgentRequest) -> AgentResponse:
        prompt = (
            f"Sender: {request.email.sender}\n"
            f"Subject: {request.email.subject}\n"
            f"Body: {request.email.body}"
        )
        result = await self._graph.ainvoke({"messages": [("user", prompt)]})
        messages = result.get("messages", [])
        category = self._normalize_label(self._final_message_text(messages))
        return AgentResponse(
            trace_id=request.trace_id,
            agent=self.name,
            data={"category": category},
            tool_calls=self._extract_tool_calls(messages),
        )
