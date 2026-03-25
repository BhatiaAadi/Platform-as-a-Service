from __future__ import annotations

import os
import uuid
from typing import Any

from a2a.client import A2AClient
from a2a.kafka_bus import KafkaBus
from a2a.models import TraceEnvelope
from inboxpilot.config_loader import load_config, resolve_service_url
from inboxpilot.models import AgentRequest, EmailInput, OrchestratorResponse
from inboxpilot.state import WorkflowState


class Orchestrator:
    def __init__(self, bus: KafkaBus | None = None) -> None:
        self._config = load_config()
        self._client = A2AClient()
        self._bus = bus

    async def run(self, email: EmailInput) -> OrchestratorResponse:
        trace_id = str(uuid.uuid4())
        state = WorkflowState(trace_id=trace_id)

        classify_port = int(os.environ["CLASSIFY_SERVICE_PORT"])
        fetch_port = int(os.environ["FETCH_SERVICE_PORT"])
        respond_port = int(os.environ["RESPOND_SERVICE_PORT"])

        classify_base = resolve_service_url(self._config["agents"]["classify"], classify_port)
        classify_url = f"{classify_base}/run"
        classify_request = AgentRequest(trace_id=trace_id, email=email, context={}).model_dump()
        classify_response = await self._client.post_json(classify_url, classify_request)
        state.add_event("classify", "agent", classify_request, classify_response)
        await self._emit(trace_id, "classify", classify_response)

        fetch_base = resolve_service_url(self._config["agents"]["fetch"], fetch_port)
        fetch_url = f"{fetch_base}/run"
        fetch_request = AgentRequest(
            trace_id=trace_id,
            email=email,
            context={"category": classify_response.get("data", {}).get("category")},
        ).model_dump()
        fetch_response = await self._client.post_json(fetch_url, fetch_request)
        state.add_event("fetch", "agent", fetch_request, fetch_response)
        await self._emit(trace_id, "fetch", fetch_response)

        respond_base = resolve_service_url(self._config["agents"]["respond"], respond_port)
        respond_url = f"{respond_base}/run"
        respond_request = AgentRequest(
            trace_id=trace_id,
            email=email,
            context={
                "category": classify_response.get("data", {}).get("category"),
                "thread": fetch_response.get("data", {}).get("thread"),
            },
        ).model_dump()
        respond_response = await self._client.post_json(respond_url, respond_request)
        state.add_event("respond", "agent", respond_request, respond_response)
        await self._emit(trace_id, "respond", respond_response)

        return OrchestratorResponse(
            trace_id=trace_id,
            steps=[event.model_dump() for event in state.events],
            final_response=respond_response.get("data", {}),
        )

    async def _emit(self, trace_id: str, source: str, event: dict[str, Any]) -> None:
        if self._bus is None:
            return
        envelope = TraceEnvelope(trace_id=trace_id, source=source, event=event)
        await self._bus.send_event(envelope.model_dump())
