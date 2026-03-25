from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class EmailInput(BaseModel):
    sender: str
    subject: str
    body: str


class AgentRequest(BaseModel):
    trace_id: str
    email: EmailInput
    context: dict[str, Any] = Field(default_factory=dict)


class AgentResponse(BaseModel):
    trace_id: str
    agent: str
    data: dict[str, Any]
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)


class ToolRequest(BaseModel):
    trace_id: str
    payload: dict[str, Any]


class ToolResponse(BaseModel):
    trace_id: str
    tool: str
    result: dict[str, Any]


class OrchestratorResponse(BaseModel):
    trace_id: str
    steps: list[dict[str, Any]]
    final_response: dict[str, Any]
