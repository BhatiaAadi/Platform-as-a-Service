from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class TraceEvent:
    name: str
    kind: str
    input: dict[str, Any]
    output: dict[str, Any]

    def model_dump(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class WorkflowState:
    trace_id: str
    events: list[TraceEvent] = field(default_factory=list)

    def add_event(self, name: str, kind: str, input_data: dict[str, Any], output_data: dict[str, Any]) -> None:
        self.events.append(
            TraceEvent(name=name, kind=kind, input=input_data, output=output_data)
        )
