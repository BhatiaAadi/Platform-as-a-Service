from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException

from inboxpilot.agents.classify_agent import ClassifyAgent
from inboxpilot.agents.fetch_agent import FetchAgent
from inboxpilot.agents.respond_agent import RespondAgent
from inboxpilot.logging_utils import get_logger
from inboxpilot.models import AgentRequest, AgentResponse


logger = get_logger("services.agent")


def _build_agent(kind: str):
    if kind == "classify":
        return ClassifyAgent()
    if kind == "fetch":
        return FetchAgent()
    if kind == "respond":
        return RespondAgent()
    raise ValueError(f"Unknown agent kind: {kind}")


agent_kind = os.getenv("AGENT_KIND")
if not agent_kind:
    raise RuntimeError("AGENT_KIND is required")

agent = _build_agent(agent_kind)
logger.info("Agent service initialized kind=%s", agent_kind)
app = FastAPI(title=f"InboxPilot Agent: {agent_kind}")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "agent": agent_kind}


@app.post("/run", response_model=AgentResponse)
async def run_agent(request: AgentRequest) -> AgentResponse:
    try:
        logger.info("Agent run start kind=%s trace_id=%s", agent_kind, request.trace_id)
        response = await agent.run(request)
        logger.info("Agent run success kind=%s trace_id=%s", agent_kind, request.trace_id)
        return response
    except Exception as exc:
        logger.exception("Agent run failed kind=%s trace_id=%s", agent_kind, request.trace_id)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting agent service kind=%s port=%s", agent_kind, port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
