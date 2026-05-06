# End-to-end testing through the web UI

This document is for anyone who needs to **run the platform locally**, **upload a zip**, and **verify behavior** without reading the test suite. It also covers common "**it doesn't run**" cases (wrong port, Docker, lost state after restart).

---

## 1. Start the platform (pick one path)

### Option A — `./build.sh` (recommended for coursework demos)

**What it does:** starts **MongoDB** and **Kafka** via Docker Compose, then runs the **supervisor** (FastAPI + small lifecycle stub processes).

**Requirements:** Docker running; Python with repo dependencies available (`pip install -e .` is attempted by the script).

```bash
cd /path/to/inboxpilot-agentic-ai
./build.sh
```

**Default URL:** [http://localhost:8080](http://localhost:8080)

`build.sh` sets `PORT` to **8080** unless you already exported `PORT`. The supervisor passes that through to uvicorn.

### Option B — `./run.sh` (HTTP only, fastest for a quick UI smoke test)

**What it does:** creates `.venv`, `pip install -e .`, installs `Platform/requirements.txt`, runs `python -m Platform.platform_service`.

**Requirements:** Python 3.11+; **Docker is required** for VM containers to appear in `docker ps`. Without Docker the platform still works — VMs run in-process instead.

```bash
./run.sh
```

**Default URL:** [http://localhost:8080](http://localhost:8080) (same `PORT` default in `platform_service`).

### Option C — `docker compose up` (everything in containers)

**What it does:** builds the **platform** image and runs **Mongo + platform** (Kafka is in the compose file; the `platform` service does not require Kafka for `local_mock` apps).

**Default URL:** [http://localhost:8000](http://localhost:8000)

The compose file sets `PORT=8000` inside the container and maps **8000:8000**.

---

## 2. Port checklist (most common "it doesn't run" mistake)

| How you started | Open in the browser |
|-----------------|---------------------|
| `./build.sh` or `./run.sh` (default) | `http://localhost:8080` |
| `docker compose up` (as in repo) | `http://localhost:8000` |
| You exported `PORT=9000` before `./build.sh` | `http://localhost:9000` |

If the page does not load, confirm the terminal shows uvicorn listening and try `curl -sS -o /dev/null -w "%{http_code}" http://localhost:8080/` (adjust port).

---

## 3. What to zip and upload

The platform expects a **`.zip`** archive that contains **exactly one** discoverable `config.yaml` (see `platform_sdk.runtime.RuntimeLoader.extract_artifact`: it searches the extracted tree with `rglob("config.yaml")`).

### Reference app (InboxPilot)

From the **repository root**, the usual approach is to zip the **`App/`** tree so that `config.yaml` and the Python package **`inboxpilot/`** sit under a single app root inside the archive.

**Recommended (zip the contents of `App/`, so `config.yaml` is at the root of the zip):**

```bash
cd App
zip -r ../inboxpilot-app.zip .
cd ..
```

**Also valid (zip the folder; one `config.yaml` under `App/`):**

```bash
zip -r inboxpilot-app.zip App/
```

**Avoid:**

- Multiple `config.yaml` files in unrelated subtrees (inspection / deploy will fail with an ambiguous layout error).
- Renaming or omitting `config.yaml`.
- Uploading `.tar.gz` or a folder without zipping — the UI only accepts **`.zip`**.

### Minimal demo

`demos/empty_app_template/` is documented in that folder's README; zip it the same way (one `config.yaml` in the tree).

---

## 4. UI walkthrough (what to click)

All steps assume the **Deploy** tab (default).

1. **Upload** — Drop `inboxpilot-app.zip` (or click the drop zone). The label should show the filename and "(ready)".

2. **Inspect** — Click **Inspect**. Expect a green message with the **number of components** (InboxPilot: **7** — orchestrator, classify, fetch, respond, calendar, imap, draft). The component list should populate.

3. **Build** — Optionally change **Pod count** (simulated placement / worker spread; default `1` is fine). Click **Build**. Expect a message with a **build id** and image/component count.

4. **Deploy** — Click **Deploy**. Expect "Deployed!" and an **App ID**. The **Orchestrate Endpoint** card shows the POST URL as copyable text. Below it, a **request form** with pre-filled JSON lets you invoke the orchestrator directly from the UI — click **Send Request** and the response JSON appears inline.

5. **Worker Pool (VMs) + Docker Containers** — After deploy, the **Worker Pool (VMs)** card shows each worker node, its tenant, **Docker container ID**, and hosted components. The **Docker Containers** card shows every running VM container (same data as `docker ps --filter label=inboxpilot.role=worker-vm`). Run `docker ps` in your terminal and you will see the containers there too. If Docker is not available, the cards say "Docker not available — VMs run in-process."

6. **Deployments** tab — Open **Deployments**. You should see a row with **App ID**, **Build ID**, and **Active** for the deployment you just created. Click the row to load **deployment details**, **pod topology** (when active), **scale** controls, and **logs** (telemetry lines).

7. **Status** tab — Open **Status**. You should see **events**, **Worker Pool (VMs)** with container IDs, **Docker Containers** table, **instances / pod table**, and **logs**. This tab **refreshes every ~5 seconds** while it is visible.

---

## 5. What exactly to test (acceptance checklist)

Use this as a literal checklist for "E2E passed".

| Step | What "good" looks like |
|------|-------------------------|
| Server | Browser loads `/` (title **InboxPilot Platform**). |
| Inspect | HTTP 200, component list non-empty, no red error banner. |
| Build | Returns a `build_id`; **Build** stays usable for a new deploy from same inspect session. |
| Deploy | Green success; **Orchestrate Endpoint** shows the URL (not `n/a`). |
| Docker Containers | `docker ps` shows containers named `inboxpilot-vm-worker-*`. UI **Docker Containers** card shows matching rows. |
| Worker Pool | **Worker Pool (VMs)** card shows worker IDs, tenant, container IDs, components. |
| Deployments list | At least one deployment; the latest shows **Active** after deploy. |
| Status | **Workers**, **Containers**, **pod_assignments** or instance table visible after deploy. |
| Orchestrate | Click **Send Request** in the orchestrate panel — response appears with `trace_id`, `steps`, `final_response`. |
| Logs | **Status** or deployment **Logs** show telemetry lines after orchestrate. |

### Invoking the app (orchestrate)

The UI now includes a **request form** directly on the Deploy tab — fill in JSON and click **Send Request**. Alternatively, copy the endpoint URL and use `curl`:

```bash
curl -sS -X POST "http://localhost:8080/api/tenants/<tenant_id>/orchestrate" \
  -H "Content-Type: application/json" \
  -d '{"sender":"alice@test.com","subject":"Schedule meeting","body":"Can we find a slot?"}' | jq .
```

**Opening the URL in a browser (GET)** now returns a JSON hint with the expected POST format — no more "Method Not Allowed".

**What "good" looks like for InboxPilot:** HTTP 200 JSON with **`trace_id`**, **`steps`** (three steps), and **`final_response`** containing a **reply** text (the bundled agents use deterministic stub logic; you should see a concrete time string such as **`2026-03-28 10:00`** in the reply).

**Why tenant id matters:** If you use the UI only, deploy does **not** let you type a tenant id; the API generates one (for example `tenant-a1b2c3`). The URL in the Orchestrate Endpoint card already contains the correct id — use **that** URL, not a guessed tenant name.

### Docker containers after deploy

After deploy, run this in your terminal:

```bash
docker ps --filter label=inboxpilot.role=worker-vm
```

You should see containers named `inboxpilot-vm-worker-{N}-{tenant_id}`, one per worker that received components. View their logs with:

```bash
docker logs inboxpilot-vm-worker-1-<tenant_id>
```

### Optional: scale (UI)

On **Deployments**, select the **active** deployment. For non-HTTP components (agents/tools), **+ Add** / **- Remove** calls `/api/scale`. The orchestrator is marked **fixed** in the UI (not scaled there). After scaling, the Worker Pool and Docker Containers cards update, and new containers may appear or old ones may be removed.

### Optional: Mongo registry

`GET /api/registry/deployments` is for persisted snapshots. With `./run.sh` and no Mongo, this may return **503** — that is **expected** and does **not** mean inspect/build/deploy failed.

---

## 6. Troubleshooting: "the code does not run"

Work through these in order.

### A. Blank page or "connection refused"

- Wrong **host/port** (see §2).
- Process exited: scroll the terminal for **tracebacks** (missing dependency, import error).
- **`./build.sh`:** if Docker is not running, `docker compose up` fails and nothing comes up — start Docker or use **`./run.sh`** instead.

### B. Inspect fails

- File must be named **`.zip`** (browser + server validation).
- **`config.yaml` missing** or **multiple** configs in the zip (see §3).
- **Invalid YAML** or forbidden keys in `config.yaml` (`command`, per-component `instances`) — see [README.md](../README.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

### C. Build fails with "Unknown deployment_id"

`deployment_id` is tied to **in-memory** state on the server. If you **restarted** the platform between **Inspect** and **Build**, you must **upload and Inspect again**.

### D. Deploy fails

- Read the **FastAPI / uvicorn terminal output** — worker deploy errors often print there.
- Ensure the zip's **`class_path`** entries resolve once the artifact is extracted (package layout matches imports, e.g. `inboxpilot/...` on `sys.path`).

### E. Orchestrate returns 404

- **Wrong `tenant_id`** in the URL (copy from the UI card after deploy).
- **No active deployment** for that tenant (re-deploy or use the URL from the last successful deploy).

### F. No Docker containers visible

- Docker not running: `docker info` should succeed.
- Image not built: the platform builds `inboxpilot-worker-vm` automatically on startup if Docker is available. Check `docker images | grep inboxpilot-worker-vm`.
- `docker ps` shows nothing: containers are only created on **deploy**, not on build/inspect.

### G. Docker-specific (compose)

```bash
docker compose ps
docker compose logs platform --tail 80
```

Confirm **mongo** is healthy when using the bundled compose file; the **platform** service waits on Mongo's healthcheck.

---

## 7. Automated parity check

The same flow is covered in code by **`tests/test_http_api_e2e.py`** (inspect → build → deploy → orchestrate → status → logs → deployments → scale). Tests disable Docker container creation for speed. If the UI flow works but `curl` fails, compare your tenant URL and JSON body to that test.

---

## Related docs

- [README.md](../README.md) — install, scripts, repo map
- [ARCHITECTURE.md](ARCHITECTURE.md) — how master/worker and the SDK fit together
