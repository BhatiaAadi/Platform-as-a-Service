"""Entrypoint for worker VM Docker containers.

Each container simulates a VM running assigned components for a tenant.
The container stays alive, printing periodic heartbeats so ``docker logs``
and ``docker ps`` show realistic activity.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time

worker_id = os.environ.get("WORKER_ID", "unknown")
tenant_id = os.environ.get("TENANT_ID", "unknown")
app_id = os.environ.get("APP_ID", "unknown")
raw_components = os.environ.get("COMPONENTS", "[]")
heartbeat_interval = int(os.environ.get("HEARTBEAT_INTERVAL", "10"))

try:
    components: list[dict[str, str]] = json.loads(raw_components)
except json.JSONDecodeError:
    components = []

running = True


def _shutdown(signum: int, _frame: object) -> None:
    global running
    print(f"[VM {worker_id}] Received signal {signum}, shutting down…", flush=True)
    running = False


signal.signal(signal.SIGTERM, _shutdown)
signal.signal(signal.SIGINT, _shutdown)

print("=" * 60, flush=True)
print(f"  Worker VM : {worker_id}", flush=True)
print(f"  Tenant    : {tenant_id}", flush=True)
print(f"  App       : {app_id}", flush=True)
print(f"  Components: {len(components)}", flush=True)
for comp in components:
    cid = comp.get("component_id", "?")
    kind = comp.get("kind", "?")
    replicas = comp.get("replicas", 1)
    print(f"    • {cid} ({kind}) x{replicas}", flush=True)
print("=" * 60, flush=True)

tick = 0
while running:
    time.sleep(heartbeat_interval)
    tick += 1
    comp_summary = ", ".join(c.get("component_id", "?") for c in components) or "none"
    print(
        f"[VM {worker_id}] heartbeat #{tick} — "
        f"tenant={tenant_id} components=[{comp_summary}]",
        flush=True,
    )

print(f"[VM {worker_id}] Exited.", flush=True)
sys.exit(0)
