from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from inboxpilot.config_loader import load_config
from inboxpilot.logging_utils import get_logger
from inboxpilot.platform_kafka import KafkaInterfaceClient, load_kafka_interface_config


logger = get_logger("services.lb")
config = load_config()
kafka_cfg = load_kafka_interface_config(config)
direct_client = KafkaInterfaceClient(kafka_cfg, client_id="lb-router", use_lb=False)

app = FastAPI(title="InboxPilot LB")


@dataclass
class InstanceRecord:
    instance_id: str
    pod_id: str
    target_kind: str
    target_name: str
    last_seen: float
    recent_requests: deque[float] = field(default_factory=deque)


registry: dict[str, dict[str, InstanceRecord]] = {}
rr_cursor: dict[str, int] = {}
registry_lock = asyncio.Lock()
STALE_SECONDS = 10.0
WINDOW_SECONDS = 1.0


def _target_key(target_kind: str, target_name: str) -> str:
    return f"{target_kind}.{target_name}"


def _prune_recent(now: float, times: deque[float]) -> None:
    while times and (now - times[0]) > WINDOW_SECONDS:
        times.popleft()


class RegisterPayload(BaseModel):
    target_kind: str
    target_name: str
    instance_id: str
    pod_id: str = ""
    timestamp: float = Field(default_factory=time.time)


class HeartbeatPayload(BaseModel):
    target_kind: str
    target_name: str
    instance_id: str
    timestamp: float = Field(default_factory=time.time)


class DeregisterPayload(BaseModel):
    target_kind: str
    target_name: str
    instance_id: str


class RpcPayload(BaseModel):
    request_id: str
    trace_id: str
    target_kind: str
    target_name: str
    payload: dict[str, Any]
    timeout_ms: int | None = None


@app.on_event("shutdown")
async def _shutdown() -> None:
    await direct_client.stop()


@app.post("/register")
async def register(payload: RegisterPayload) -> dict[str, Any]:
    key = _target_key(payload.target_kind, payload.target_name)
    now = float(payload.timestamp or time.time())
    async with registry_lock:
        target_map = registry.setdefault(key, {})
        target_map[payload.instance_id] = InstanceRecord(
            instance_id=payload.instance_id,
            pod_id=payload.pod_id,
            target_kind=payload.target_kind,
            target_name=payload.target_name,
            last_seen=now,
        )
    logger.info("lb_register target=%s instance=%s pod=%s", key, payload.instance_id, payload.pod_id)
    return {"ok": True}


@app.post("/heartbeat")
async def heartbeat(payload: HeartbeatPayload) -> dict[str, Any]:
    key = _target_key(payload.target_kind, payload.target_name)
    now = float(payload.timestamp or time.time())
    async with registry_lock:
        target_map = registry.setdefault(key, {})
        record = target_map.get(payload.instance_id)
        if record is None:
            target_map[payload.instance_id] = InstanceRecord(
                instance_id=payload.instance_id,
                pod_id="",
                target_kind=payload.target_kind,
                target_name=payload.target_name,
                last_seen=now,
            )
        else:
            record.last_seen = now
    return {"ok": True}


@app.post("/deregister")
async def deregister(payload: DeregisterPayload) -> dict[str, Any]:
    key = _target_key(payload.target_kind, payload.target_name)
    async with registry_lock:
        target_map = registry.get(key, {})
        target_map.pop(payload.instance_id, None)
    logger.info("lb_deregister target=%s instance=%s", key, payload.instance_id)
    return {"ok": True}


@app.post("/rpc")
async def rpc(payload: RpcPayload) -> dict[str, Any]:
    key = _target_key(payload.target_kind, payload.target_name)
    now = time.time()
    async with registry_lock:
        target_map = registry.get(key, {})
        for instance_id in list(target_map.keys()):
            if (now - target_map[instance_id].last_seen) > STALE_SECONDS:
                target_map.pop(instance_id, None)

        eligible = list(target_map.values())
        if not eligible:
            raise HTTPException(status_code=503, detail=f"No LB instances available for {key}")

        cursor = rr_cursor.get(key, 0) % len(eligible)
        rr_cursor[key] = (cursor + 1) % len(eligible)
        chosen = eligible[cursor]

        health_rows: list[dict[str, Any]] = []
        for row in eligible:
            _prune_recent(now, row.recent_requests)
            health_rows.append(
                {
                    "instance_id": row.instance_id,
                    "pod_id": row.pod_id,
                    "rps_1s": len(row.recent_requests),
                }
            )
        chosen.recent_requests.append(now)

    logger.info("lb_route target=%s eligible=%s chosen=%s", key, health_rows, chosen.instance_id)
    try:
        data = await direct_client.call(
            target_kind=payload.target_kind,
            target_name=payload.target_name,
            trace_id=payload.trace_id,
            payload=payload.payload,
            timeout_ms=payload.timeout_ms,
            target_instance=chosen.instance_id,
            request_id=payload.request_id,
        )
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, "request_id": payload.request_id, "target_instance": chosen.instance_id, "data": data}


@app.get("/metrics")
async def metrics() -> dict[str, Any]:
    now = time.time()
    rows: list[dict[str, Any]] = []
    async with registry_lock:
        for key in list(registry.keys()):
            target_map = registry.get(key, {})
            for instance_id in list(target_map.keys()):
                rec = target_map[instance_id]
                if (now - rec.last_seen) > STALE_SECONDS:
                    target_map.pop(instance_id, None)
                    continue
                _prune_recent(now, rec.recent_requests)
                rows.append(
                    {
                        "target": key,
                        "target_kind": rec.target_kind,
                        "target_name": rec.target_name,
                        "instance_id": rec.instance_id,
                        "pod_id": rec.pod_id,
                        "rps_1s": len(rec.recent_requests),
                        "last_seen_age_s": round(now - rec.last_seen, 3),
                    }
                )
    rows.sort(key=lambda item: (item["target"], item["instance_id"]))
    return {"ok": True, "instances": rows, "timestamp": now}


def main() -> None:
    port = int("8100")
    logger.info("Starting load balancer service port=%s", port)
    uvicorn.run(app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
