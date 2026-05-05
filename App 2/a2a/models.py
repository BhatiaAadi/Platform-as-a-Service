from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class TraceEnvelope(BaseModel):
    trace_id: str
    source: str
    event: dict[str, Any]
