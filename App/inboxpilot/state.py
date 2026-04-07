from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TraceEvent(BaseModel):
    name: str
    kind: str
    input: dict[str, Any]
    output: dict[str, Any]


class WorkflowState(BaseModel):
    trace_id: str
    events: list[TraceEvent] = Field(default_factory=list)

    def add_event(self, name: str, kind: str, input_data: dict[str, Any], output_data: dict[str, Any]) -> None:
        self.events.append(
            TraceEvent(name=name, kind=kind, input=input_data, output=output_data)
        )
