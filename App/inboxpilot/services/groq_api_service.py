from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException

from inboxpilot.logging_utils import get_logger


app = FastAPI(title="InboxPilot Secret Service: get-groq-api")
logger = get_logger("services.get_groq_api")


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "deprecated",
        "service": "get-groq-api",
        "detail": "Use GROQ_API_KEY environment variable directly.",
    }


@app.get("/run")
async def run() -> dict[str, str]:
    logger.warning("Deprecated secret endpoint called")
    api_key = os.getenv("GROQ_API_KEY", "")
    if not api_key:
        logger.error("Deprecated secret service missing GROQ_API_KEY")
        raise HTTPException(status_code=500, detail="GROQ_API_KEY is not set")
    logger.info("Deprecated secret service returned api key metadata")
    return {"api_key": api_key}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    logger.info("Starting get-groq-api service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
