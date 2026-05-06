from __future__ import annotations

import uuid
from typing import Any, TypedDict

from inboxpilot.state import WorkflowState
from platform_sdk import PlatformClient


class OrchestratorGraphState(TypedDict):
    trace_id: str
    email: dict[str, Any]
    classify_result: dict[str, Any]
    fetch_result: dict[str, Any]
    respond_result: dict[str, Any]


class Orchestrator:
    def __init__(self, platform_client: PlatformClient) -> None:
        self._platform = platform_client

    async def _classify_node(self, state: OrchestratorGraphState) -> dict[str, Any]:
        response = await self._platform.call_agent(
            "classify",
            state["trace_id"],
            {"email": state["email"], "context": {}},
        )
        await self._emit(state["trace_id"], "classify", response)
        return {"classify_result": response}

    async def _fetch_node(self, state: OrchestratorGraphState) -> dict[str, Any]:
        response = await self._platform.call_agent(
            "fetch",
            state["trace_id"],
            {
                "email": state["email"],
                "context": {"category": state["classify_result"].get("data", {}).get("category")},
            },
        )
        await self._emit(state["trace_id"], "fetch", response)
        return {"fetch_result": response}

    async def _respond_node(self, state: OrchestratorGraphState) -> dict[str, Any]:
        response = await self._platform.call_agent(
            "respond",
            state["trace_id"],
            {
                "email": state["email"],
                "context": {
                    "category": state["classify_result"].get("data", {}).get("category"),
                    "thread": state["fetch_result"].get("data", {}).get("thread"),
                },
            },
        )
        await self._emit(state["trace_id"], "respond", response)
        return {"respond_result": response}

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def run(self, email: dict[str, Any]) -> dict[str, Any]:
        trace_id = str(uuid.uuid4())
        state = WorkflowState(trace_id=trace_id)

        graph_state: OrchestratorGraphState = {
            "trace_id": trace_id,
            "email": email,
            "classify_result": {},
            "fetch_result": {},
            "respond_result": {},
        }
        graph_state.update(await self._classify_node(graph_state))
        graph_state.update(await self._fetch_node(graph_state))
        graph_state.update(await self._respond_node(graph_state))

        classify_response = graph_state["classify_result"]
        fetch_response = graph_state["fetch_result"]
        respond_response = graph_state["respond_result"]

        state.add_event("classify", "agent", {"email": email}, classify_response)
        state.add_event(
            "fetch", "agent", {"category": classify_response.get("data", {}).get("category")}, fetch_response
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

        return {
            "trace_id": trace_id,
            "steps": [event.model_dump() for event in state.events],
            "final_response": respond_response.get("data", {}),
        }

    async def _emit(self, trace_id: str, source: str, event: dict[str, Any]) -> None:
        await self._platform.emit_trace(trace_id, source, event)
