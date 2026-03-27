from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException

from inboxpilot.models import ToolRequest, ToolResponse
from inboxpilot.tools.draft_tool import DraftTool


tool = DraftTool()
app = FastAPI(title="InboxPilot Tool: draft")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "tool": "draft"}


@app.post("/run", response_model=ToolResponse)
async def run_tool(request: ToolRequest) -> ToolResponse:
    try:
        result = tool.run(request.payload)
        return ToolResponse(trace_id=request.trace_id, tool="draft", result=result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
