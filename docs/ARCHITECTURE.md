# Architecture

## 1. High level (what it does, in plain language)

**InboxPilot Agentic AI** is a small **platform for running multi-step “agentic” apps** from a zip file. You upload an application archive through a web UI. The platform **reads a declarative `config.yaml`**, figures out which Python classes are agents, tools, and the orchestrator service, and **starts them as cooperating processes** (in this repository they run **in the same Python process pool** behind a **master** and several **workers** for simulation).

When a user sends a request (for example “handle this email”), the **orchestrator** runs a fixed workflow: it calls the **classify** agent, then **fetch**, then **respond**. Those agents call **tools** (calendar, IMAP stub, draft) through a **message layer**. For local development that layer is an **in-memory mock**; in production-style mode it can be **Kafka**.

**Tenants** are isolated: each deployment gets its own tenant id, and routing keys include **tenant** and **application id** so one tenant’s traffic never hits another’s handlers.

**MongoDB** (optional but wired) stores a **snapshot** of each deployment (instance counts and pod-style placement metadata) so you can inspect what the platform recorded.

---

## 2. Repository map (where things live)

| Area | Purpose |
|------|---------|
| **`platform_sdk/`** | Installable library (`pip install -e .`). Base classes for components, RPC client (`PlatformClient`), transport settings, telemetry, ZIP extraction + `importlib` loading. |
| **`Platform/`** | Control plane: FastAPI app, master/worker orchestration, status JSON, Mongo registry, web UI, observability CLI, long-running **daemons** for supervised startup. |
| **`App/`** | Primary **reference application** (InboxPilot) packaged as the tree you would zip and upload. |
| **`App 2/`** | Second copy of the same pattern (alternate sample / coursework variant). |
| **`demos/empty_app_template/`** | Smallest valid artefact: one service class + `config.yaml`. |
| **`tests/`** | Pytest: SDK, master/worker flows, HTTP API, telemetry. |
| **`docker-compose.yml`** | **MongoDB** + **Kafka** + **platform** container for a one-command stack. |
| **`Dockerfile`** | Production-ish image: installs `platform-sdk`, platform deps, runs **`master_supervisor`**. |

Generated at runtime (gitignored): `Platform/data/` — uploads, master runtime, worker extract dirs, telemetry `events.jsonl`, status timeline JSON.

---

## 3. Runtime components

### 3.1 FastAPI control plane (`Platform/platform_service.py`)

- Serves static **web** (`Platform/web/`).
- **Inspect** — stores uploaded zip, calls `MasterNode.inspect_artifact`.
- **Build** — registers artefact with master.
- **Deploy** — `MasterNode.deploy` with optional **`instances`** map (replica counts per component id). Defaults to **1** of each component if the map is empty.
- **Scale** — adjust one component’s replica count.
- **Orchestrate** — `POST /api/tenants/{tenant_id}/orchestrate` proxies to the deployed app’s entrypoint service via `PlatformClient`.
- **Registry** — `GET /api/registry/deployments` reads Mongo snapshot collection (503 if DB unavailable).

### 3.2 Master node (`Platform/master_node.py`)

- Holds **build artefacts** (zip paths) keyed by `build_id`.
- **Deploy**: computes desired replica counts, **round-robin assigns replicas across `WorkerNode` instances**, awaits each worker’s `deploy`, stores deployment dict, writes:

  - `Platform/data/runtime/deployments/<tenant>/instances.yaml`
  - `.../pod.yaml` (placement list: node id + services)
  - `.../deployment.json`

- **Scale**: add/remove replicas on the worker that currently has most/least of a component.
- **Invoke entrypoint**: builds `PlatformClient(local_mock, tenant_id, app_id)` and `call_service(entrypoint, ...)`.

### 3.3 Worker node (`Platform/worker_node.py`)

- For each tenant: **extracts zip** to disk, adds app root to `sys.path`, **`load_app_config`**, keeps `RuntimeLoader`.
- **Replicas**: for each component id, instantiates class from **`class_path`**, calls `start()` / `stop()`.
- **Registration**: each live component registers a handler on **`LocalMockManager`** keyed by `(tenant_id, app_id, kind, name)`.

### 3.4 SDK (`platform_sdk/`)

- **`load_app_config`**: validates YAML — **rejects** `command` and **`instances`** in components (those belong to deploy API only).
- **`RuntimeLoader`**: `extract_artifact`, `instantiate_component` (import class, must subclass `BaseComponent`).
- **`PlatformClient` / `PlatformTransportSettings`**: RPC; **`target_app_id`** on `call_*` for cross-app calls.
- **`LocalMockManager`**: in-process async dispatch + round-robin among replicas.
- **`StreamingTransportBackend`** (alias `KafkaBroker`): optional Kafka request/response pattern with tenant-namespaced topics.
- **`launch`**: derives `python -m <module>` argv from **`class_path`** when an external runner needs a command line (not stored in app YAML).
- **Telemetry**: append-only JSONL under `Platform/data/telemetry/events.jsonl` (or `PLATFORM_TELEMETRY_DIR`).

### 3.5 Supervised bootstrap (`Platform/daemons/master_supervisor.py`)

- Intended for `./build.sh`: brings up Docker **Mongo + Kafka**, then runs **uvicorn** for the FastAPI app and, by default, two **stub** Python loops (`vm_lifecycle_stub`, `app_lifecycle_stub`) so `ps aux` shows separate long-lived processes. Stubs are placeholders for real VM / per-node lifecycle managers.

---

## 4. Application contract (`config.yaml`)

Top-level sections:

- **`app`**: `app_id`, `entrypoint` (component id), `entrypoint_path` (HTTP path label for UI).
- **`platform`**: `broker` — `local_mock` or `kafka`.
- **`messaging`**: topic names + nested **`kafka.bootstrap_servers`** (required for schema validation even in mock mode).
- **`components`**: map of component id → **`kind`** (`service` | `agent` | `tool`), **`class_path`**, optional **`expose_http`**, **`route`**, **`settings`**.

No shell commands, no `python -m` lines, no per-component `instances` in the zip.

---

## 5. Data stores

| Store | Format | Content |
|-------|--------|---------|
| Status timeline | `Platform/data/status.json` | Short UI event log; each append also emits telemetry. |
| Telemetry | `Platform/data/telemetry/events.jsonl` | Structured JSON lines. |
| MongoDB | Database `PLATFORM_DB` (default `platform_repo`), collection `deployment_snapshots` | Latest YAML-ish views + JSON blob per tenant. |
| Master filesystem | `Platform/data/runtime/` | Artefact zips, per-tenant deployment files, worker sandboxes. |

---

## 6. Networking and isolation

- **HTTP**: single control plane port (`PORT`, default 8080 local / 8000 in compose).
- **RPC keys**: `(tenant_id, app_id, component_kind, component_name)` — prevents cross-tenant and cross-app accidental routing.
- **Kafka** (when `broker: kafka`): topics are **tenant-prefixed**; request payload includes `target_app_id` for workers.

---

## 7. Testing strategy

- **`tests/test_platform_e2e.py`**: phases (telemetry, SDK, workers, tenancy, deploy/scale, API helpers).
- **`tests/test_http_api_e2e.py`**: Starlette `TestClient` full HTTP flow.
- **`tests/test_master_worker_flow.py`**: zip `App/`, two tenants, isolation, scale.
- **`tests/test_sdk_local_mock.py`**, **`tests/test_telemetry.py`**: unit-level SDK and filters.

Run: `PYTHONPATH='.:./App' pytest tests/ -q`

---

## 8. Evolution notes

Older designs used a separate **`platform_core`** Docker-compose code path (inspector, GridFS, generated compose). That layer was **removed** from this tree; the **master/worker + SDK** path above is the single supported control-plane implementation. A future iteration can reintroduce per-artifact Docker images by calling the same `RuntimeLoader` from container entrypoints.
