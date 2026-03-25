from __future__ import annotations

from abc import ABC, abstractmethod

from inboxpilot.models import AgentRequest, AgentResponse


class BaseAgent(ABC):
    name: str

    @abstractmethod
    async def run(self, request: AgentRequest) -> AgentResponse:
        raise NotImplementedError
