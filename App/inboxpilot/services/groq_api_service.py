from __future__ import annotations

import os

from fastapi import FastAPI, HTTPException


app = FastAPI(title="InboxPilot Secret Service: get-groq-api")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "get-groq-api"}


@app.get("/run")
async def run() -> dict[str, str]:
    api_key = "GROQ_API_KEY_PLACEHOLDER"
    if not api_key:
        raise HTTPException(status_code=500, detail="GROQ_API_KEY is not set")
    return {"api_key": api_key}


def main() -> None:
    import uvicorn

    port = int(os.getenv("PORT", "8082"))
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
