# InboxPilot Agentic AI

Multi-tenant **control plane** + **installable SDK** for agentic applications shipped as a **zip** with declarative `config.yaml` and Python subclasses.

**Full architecture:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)  
**UI end-to-end testing (zip, ports, curl orchestrate):** [docs/UI_E2E_TESTING.md](docs/UI_E2E_TESTING.md)  
**Cursor / agent rules:** [CLAUDE.md](CLAUDE.md)  
**Historical roadmap:** [refactor.md](refactor.md)

---

## Quick start

### Prerequisites

- Python **3.11+** (3.14 works with current dependency pins on your machine)
- **Docker** (for `./build.sh` infra: Mongo + Kafka)
- Optional: **MongoDB** already running if you only use `./run.sh` and want registry snapshots

### Install the SDK (app or test checkout)

```bash
pip install -e .
# optional Kafka client for broker mode kafka:
pip install -e ".[kafka]"
```

### Run the platform (recommended: infra + supervisor)

Starts Mongo, Kafka, then a **long-lived supervisor** (uvicorn + small lifecycle stub processes):

```bash
./build.sh
```

Open **http://localhost:8080** unless `PORT` overrides it (Dockerfile uses `PORT=8000` → **http://localhost:8000** in compose).

### Run the platform (quick dev: HTTP only)

```bash
./run.sh
```

Creates `.venv`, `pip install -e .`, installs `Platform/requirements.txt`, runs `python -m Platform.platform_service`.

### Docker Compose (Mongo + Kafka + platform container)

```bash
docker compose up -d --build
```

---

## Repository tree (logical)

```
.
├── pyproject.toml              # installable package: platform-sdk → platform_sdk/
├── Dockerfile                  # image: SDK + Platform, CMD = master_supervisor
├── docker-compose.yml          # mongo, kafka, platform
├── build.sh                    # docker compose up (mongo+kafka) + master_supervisor
├── run.sh                      # venv + FastAPI only
├── CLAUDE.md                   # short agent/workspace rules
├── refactor.md                 # historical phased plan
├── docs/
│   └── ARCHITECTURE.md         # detailed architecture + high-level overview
├── platform_sdk/               # BaseComponent, PlatformClient, transport, telemetry, RuntimeLoader, launch
├── Platform/
│   ├── platform_service.py     # FastAPI + static web
│   ├── master_node.py
│   ├── worker_node.py
│   ├── paths.py                # DATA_DIR, MONGO_URI, …
│   ├── status_store.py         # UI status timeline + telemetry on append
│   ├── registry_store.py       # Mongo deployment_snapshots
│   ├── daemons/                # master_supervisor, lifecycle stubs
│   ├── observability/          # telemetry re-exports, platform_monitor.py, logger
│   └── web/                    # index.html, script.js, style.css
├── App/                        # reference InboxPilot app (zip this for upload)
│   ├── config.yaml
│   ├── requirements.txt
│   └── inboxpilot/
├── App 2/                      # alternate copy of the same pattern
├── demos/empty_app_template/   # minimal demo artefact + README
└── tests/                      # pytest suite
```

`Platform/data/` is **created at runtime** and is **gitignored** (uploads, telemetry, master/worker state).

---

## Typical workflow (UI or API)

1. **Zip** `App/` (or your app): `zip -r app.zip App/`
2. **Inspect** — `POST /api/inspect` with the zip → lists components from `config.yaml`
3. **Build** — `POST /api/build` with `deployment_id` → stores artefact, returns `build_id`
4. **Deploy** — `POST /api/deploy` with `build_id`, optional `tenant_id`, optional **`instances`** map (`{ "classify": 2, … }`). Empty map ⇒ one replica per component.
5. **Call app** — `POST /api/tenants/{tenant_id}/orchestrate` with JSON body (email fields for InboxPilot).
6. **Scale** — `POST /api/scale` with `component_id`, `replicas`, optional `tenant_id`
7. **Registry** (Mongo up) — `GET /api/registry/deployments`

---

## Configuration rules (apps)

- **`config.yaml`**: `app`, `platform`, `messaging`, `components` with **`class_path`** and **`kind`** only for processes — **no** `command`, **no** `instances` in the zip.
- **Replica counts** are supplied only at **deploy** time; the master writes `instances.yaml` and `pod.yaml` under `Platform/data/runtime/deployments/<tenant>/`.
- **Local tests without Kafka:** `platform.broker: local_mock` in YAML (default).

---

## Observability

```bash
python Platform/observability/platform_monitor.py --follow
python Platform/observability/platform_monitor.py --tenant-id tenant-a --limit 50
```

Telemetry file: `Platform/data/telemetry/events.jsonl` (override with `PLATFORM_TELEMETRY_DIR`).

---

## Testing

```bash
export PYTHONPATH=".:./App${PYTHONPATH:+:$PYTHONPATH}"
python -m pytest tests/ -q
```

---

## Licence / course context

Course / internal project; not published as open-source on PyPI. The `pyproject.toml` name `platform-sdk` is for **editable local installs** only unless you publish it.
