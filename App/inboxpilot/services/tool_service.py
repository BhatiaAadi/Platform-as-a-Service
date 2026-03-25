from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException

from inboxpilot.models import ToolRequest, ToolResponse
from inboxpilot.tools.calendar_tool import CalendarTool
from inboxpilot.tools.draft_tool import DraftTool
from inboxpilot.tools.imap_tool import ImapTool


def _build_tool(kind: str):
    if kind == "calendar":
        return CalendarTool()
    if kind == "imap":
        return ImapTool()
    if kind == "draft":
        return DraftTool()
    raise ValueError(f"Unknown tool kind: {kind}")


tool_kind = os.getenv("TOOL_KIND")
if not tool_kind:
    raise RuntimeError("TOOL_KIND is required")


tool = _build_tool(tool_kind)
app = FastAPI(title=f"InboxPilot Tool: {tool_kind}")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "tool": tool_kind}


@app.post("/run", response_model=ToolResponse)
async def run_tool(request: ToolRequest) -> ToolResponse:
    try:
        result = tool.run(request.payload)
        return ToolResponse(trace_id=request.trace_id, tool=tool_kind, result=result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
