# End-to-end testing through the web UI

This document is for anyone who needs to **run the platform locally**, **upload a zip**, and **verify behavior** without reading the test suite. It also covers common “**it doesn’t run**” cases (wrong port, Docker, lost state after restart).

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

**Requirements:** Python 3.11+; **Docker is not required** for the core inspect → build → deploy → orchestrate path (Mongo/Kafka are optional extras).

```bash
./run.sh
```

**Default URL:** [http://localhost:8080](http://localhost:8080) (same `PORT` default in `platform_service`).

### Option C — `docker compose up` (everything in containers)

**What it does:** builds the **platform** image and runs **Mongo + platform** (Kafka is in the compose file; the `platform` service does not require Kafka for `local_mock` apps).

**Default URL:** [http://localhost:8000](http://localhost:8000)

The compose file sets `PORT=8000` inside the container and maps **8000:8000**.

---

## 2. Port checklist (most common “it doesn’t run” mistake)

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

`demos/empty_app_template/` is documented in that folder’s README; zip it the same way (one `config.yaml` in the tree).

---

## 4. UI walkthrough (what to click)

All steps assume the **Deploy** tab (default).

1. **Upload**  
   Drop `inboxpilot-app.zip` (or click the drop zone). The label should show the filename and “(ready)”.

2. **Inspect**  
   Click **Inspect**. Expect a green message with the **number of components** (InboxPilot: **7** — orchestrator, classify, fetch, respond, calendar, imap, draft). The component list should populate.

3. **Build**  
   Optionally change **Pod count** (simulated placement / worker spread; default `1` is fine). Click **Build**. Expect a message with a **build id** and image/component count.

4. **Deploy**  
   Click **Deploy**. Expect “Deployed!” and an **App ID**. The card **Deployed App URL** should show a link — this is the **orchestrate** endpoint for this deployment.

5. **Deployments** tab  
   Open **Deployments**. You should see a row with **App ID**, **Build ID**, and **Active** for the deployment you just created. Click the row to load **deployment details**, **pod topology** (when active), **scale** controls, and **logs** (telemetry lines).

6. **Status** tab  
   Open **Status**. You should see **events**, **instances / pod table**, and the same **orchestrator** URL if an active deployment exists. This tab **refreshes every ~5 seconds** while it is visible.

---

## 5. What exactly to test (acceptance checklist)

Use this as a literal checklist for “E2E passed”.

| Step | What “good” looks like |
|------|-------------------------|
| Server | Browser loads `/` (title **InboxPilot Platform**). |
| Inspect | HTTP 200, component list non-empty, no red error banner. |
| Build | Returns a `build_id`; **Build** stays usable for a new deploy from same inspect session. |
| Deploy | Green success; **Deployed App URL** is **not** `n/a`. |
| Deployments list | At least one deployment; the latest shows **Active** after deploy. |
| Status | **Workers** present in JSON-driven UI; **pod_assignments** or instance table after deploy. |
| Logs | **Status** or deployment **Logs** show telemetry lines after flow runs (may require orchestrate — see below). |

### Invoking the app (orchestrate)

The UI **does not** include a form to POST email JSON. After deploy, **copy the “Deployed App URL”** (it looks like  
`http://localhost:8080/api/tenants/<tenant_id>/orchestrate`).

Then run (replace `<tenant_id>` and port if needed):

```bash
curl -sS -X POST "http://localhost:8080/api/tenants/<tenant_id>/orchestrate" \
  -H "Content-Type: application/json" \
  -d '{"sender":"alice@test.com","subject":"Schedule meeting","body":"Can we find a slot?"}' | jq .
```

**What “good” looks like for InboxPilot:** HTTP 200 JSON with **`trace_id`**, **`steps`** (three steps), and **`final_response`** containing a **reply** text (the bundled agents use deterministic stub logic; you should see a concrete time string such as **`2026-03-28 10:00`** in the reply).

**Why tenant id matters:** If you use the UI only, deploy does **not** let you type a tenant id; the API generates one (for example `tenant-a1b2c3`). The link in the UI already contains the correct id — use **that** URL, not a guessed tenant name.

### Optional: scale (UI)

On **Deployments**, select the **active** deployment. For non-HTTP components (agents/tools), **+ Add** / **- Remove** calls `/api/scale`. The orchestrator is marked **fixed** in the UI (not scaled there). After scaling, reopen **Status** or trigger deployment detail reload to see updated counts.

### Optional: Mongo registry

`GET /api/registry/deployments` is for persisted snapshots. With `./run.sh` and no Mongo, this may return **503** — that is **expected** and does **not** mean inspect/build/deploy failed.

---

## 6. Troubleshooting: “the code does not run”

Work through these in order.

### A. Blank page or “connection refused”

- Wrong **host/port** (see §2).
- Process exited: scroll the terminal for **tracebacks** (missing dependency, import error).
- **`./build.sh`:** if Docker is not running, `docker compose up` fails and nothing comes up — start Docker or use **`./run.sh`** instead.

### B. Inspect fails

- File must be named **`.zip`** (browser + server validation).
- **`config.yaml` missing** or **multiple** configs in the zip (see §3).
- **Invalid YAML** or forbidden keys in `config.yaml` (`command`, per-component `instances`) — see [README.md](../README.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

### C. Build fails with “Unknown deployment_id”

`deployment_id` is tied to **in-memory** state on the server. If you **restarted** the platform between **Inspect** and **Build**, you must **upload and Inspect again**.

### D. Deploy fails

- Read the **FastAPI / uvicorn terminal output** — worker deploy errors often print there.
- Ensure the zip’s **`class_path`** entries resolve once the artifact is extracted (package layout matches imports, e.g. `inboxpilot/...` on `sys.path`).

### E. Orchestrate returns 404

- **Wrong `tenant_id`** in the URL (copy from the UI link after deploy).
- **No active deployment** for that tenant (re-deploy or use the URL from the last successful deploy).

### F. Docker-specific

```bash
docker compose ps
docker compose logs platform --tail 80
```

Confirm **mongo** is healthy when using the bundled compose file; the **platform** service waits on Mongo’s healthcheck.

---

## 7. Automated parity check

The same flow is covered in code by **`tests/test_http_api_e2e.py`** (inspect → build → deploy → orchestrate → status → logs → deployments → scale). If the UI flow works but `curl` fails, compare your tenant URL and JSON body to that test.

---

## Related docs

- [README.md](../README.md) — install, scripts, repo map  
- [ARCHITECTURE.md](ARCHITECTURE.md) — how master/worker and the SDK fit together
