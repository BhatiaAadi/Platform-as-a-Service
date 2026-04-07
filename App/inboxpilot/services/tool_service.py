from __future__ import annotations

import os

from fastapi import FastAPI

app = FastAPI(title="InboxPilot Legacy Tool Dispatcher")


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "error",
        "service": "tool_service",
        "detail": "Deprecated. Use calendar_service, imap_service, or draft_service.",
    }


def main() -> None:
    raise RuntimeError(
        "tool_service.py is deprecated. Start dedicated services instead: "
        "inboxpilot.services.calendar_service, inboxpilot.services.imap_service, "
        "inboxpilot.services.draft_service."
    )


if __name__ == "__main__":
    main()
