# Platform — agent workspace rule

This repo is a **simulated multi-tenant control plane** plus an **installable SDK** (`platform_sdk`). The live API path is **FastAPI → `MasterNode` → `WorkerNode`** with in-process components and optional **MongoDB** for deployment snapshots.

## Layout (authoritative)

| Path | Role |
|------|------|
| `platform_sdk/` | `pip install -e .` — `BaseAgent` / `BaseTool` / `BaseService`, `PlatformClient`, local-mock or Kafka transport, telemetry, `RuntimeLoader` |
| `Platform/` | HTTP UI + API (`platform_service.py`), `master_node.py`, `worker_node.py`, `paths.py`, `status_store.py`, `registry_store.py`, `daemons/`, `observability/`, `web/` |
| `App/`, `App 2/` | Sample zips: `config.yaml` + Python classes only (no shell commands, no `instances` in YAML) |
| `demos/empty_app_template/` | Minimal artefact layout |
| `docs/ARCHITECTURE.md` | Full architecture |

## Pod / scaling note

Replica counts and placement are decided at **deploy** time (`instances` in the deploy API); the master writes `instances.yaml` and `pod.yaml` under `Platform/data/runtime/.../deployments/<tenant>/`. Worker placement uses a least-loaded pool of `WorkerNode` instances.

## Critical invariant (worker loop)

When adding any **per-pod** placement logic, outer loop must be **pods**, inner loop **components** — not the reverse — so each pod groups all co-located components.

See `docs/ARCHITECTURE.md` for diagrams and API flow.
