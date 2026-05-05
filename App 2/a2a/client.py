from __future__ import annotations

from typing import Any

import httpx

from inboxpilot.logging_utils import get_logger


logger = get_logger("a2a.client")


class A2AClient:
    def __init__(self, timeout: float = 10.0) -> None:
        self._timeout = timeout

    async def post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        logger.info("POST %s payload_keys=%s", url, sorted(payload.keys()))
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                response = await client.post(url, json=payload)
                response.raise_for_status()
            except httpx.HTTPError:
                body = ""
                if "response" in locals() and response is not None:
                    body = (response.text or "")[:800]
                    logger.exception(
                        "POST %s failed status=%s body=%s",
                        url,
                        getattr(response, "status_code", "unknown"),
                        body,
                    )
                else:
                    logger.exception("POST %s failed before receiving response", url)
                raise

            logger.info("POST %s status=%s", url, response.status_code)
            return response.json()
