from __future__ import annotations

import uuid
from typing import Any, TypedDict

from a2a.client import A2AClient
from a2a.kafka_bus import KafkaBus
from a2a.models import TraceEnvelope
from langgraph.graph import END, START, StateGraph

from inboxpilot.config_loader import load_config
from inboxpilot.models import AgentRequest, EmailInput, OrchestratorResponse
from inboxpilot.service_registry import resolve_component_url
from inboxpilot.state import WorkflowState


class OrchestratorGraphState(TypedDict):
    trace_id: str
    email: EmailInput
    classify_result: dict[str, Any]
    fetch_result: dict[str, Any]
    respond_result: dict[str, Any]


class Orchestrator:
    """LangGraph-based orchestrator.

    Each node in the graph sends an HTTP request (via A2AClient) to the
    corresponding agent's deployed endpoint.  Agents in turn communicate
    with their tool endpoints the same way.  Nothing is called in-process
    — every component stays fully decoupled and independently deployable.
    """

    def __init__(self, bus: KafkaBus | None = None) -> None:
        self._config = load_config()
        self._client = A2AClient()
        self._bus = bus
        self._graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(OrchestratorGraphState)
        graph.add_node("run_classify", self._classify_node)
        graph.add_node("run_fetch", self._fetch_node)
        graph.add_node("run_respond", self._respond_node)
        graph.add_edge(START, "run_classify")
        graph.add_edge("run_classify", "run_fetch")
        graph.add_edge("run_fetch", "run_respond")
        graph.add_edge("run_respond", END)
        return graph.compile()

    # ------------------------------------------------------------------
    # Graph nodes — each calls the remote agent endpoint via A2AClient
    # ------------------------------------------------------------------

    async def _classify_node(self, state: OrchestratorGraphState) -> dict[str, Any]:
        base = resolve_component_url(self._config, "agents", "classify")
        request = AgentRequest(
            trace_id=state["trace_id"], email=state["email"], context={}
        ).model_dump()
        response = await self._client.post_json(f"{base}/run", request)
        await self._emit(state["trace_id"], "classify", response)
        return {"classify_result": response}

    async def _fetch_node(self, state: OrchestratorGraphState) -> dict[str, Any]:
        base = resolve_component_url(self._config, "agents", "fetch")
        request = AgentRequest(
            trace_id=state["trace_id"],
            email=state["email"],
            context={"category": state["classify_result"].get("data", {}).get("category")},
        ).model_dump()
        response = await self._client.post_json(f"{base}/run", request)
        await self._emit(state["trace_id"], "fetch", response)
        return {"fetch_result": response}

    async def _respond_node(self, state: OrchestratorGraphState) -> dict[str, Any]:
        base = resolve_component_url(self._config, "agents", "respond")
        request = AgentRequest(
            trace_id=state["trace_id"],
            email=state["email"],
            context={
                "category": state["classify_result"].get("data", {}).get("category"),
                "thread": state["fetch_result"].get("data", {}).get("thread"),
            },
        ).model_dump()
        response = await self._client.post_json(f"{base}/run", request)
        await self._emit(state["trace_id"], "respond", response)
        return {"respond_result": response}

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def run(self, email: EmailInput) -> OrchestratorResponse:
        trace_id = str(uuid.uuid4())
        state = WorkflowState(trace_id=trace_id)

        graph_state = await self._graph.ainvoke(
            {
                "trace_id": trace_id,
                "email": email,
                "classify_result": {},
                "fetch_result": {},
                "respond_result": {},
            }
        )

        classify_response = graph_state["classify_result"]
        fetch_response = graph_state["fetch_result"]
        respond_response = graph_state["respond_result"]

        state.add_event("classify", "agent", {"email": email.model_dump()}, classify_response)
        state.add_event(
            "fetch",
            "agent",
            {"category": classify_response.get("data", {}).get("category")},
            fetch_response,
        )
        state.add_event(
            "respond",
            "agent",
            {
                "category": classify_response.get("data", {}).get("category"),
                "thread": fetch_response.get("data", {}).get("thread"),
            },
            respond_response,
        )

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
