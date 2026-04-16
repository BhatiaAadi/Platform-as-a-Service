# InboxPilot + Platform Study Quiz

## 1) Progress So Far (Project Snapshot)

### What is already implemented

- The repository is split into two working systems:
  - `App/`: InboxPilot business workflow (orchestrator, agents, tools, UI).
  - `Platform/`: generic build/deploy control plane.
- Platform APIs are implemented in `platform_service.py`:
  - `POST /api/inspect`
  - `POST /api/build`
  - `POST /api/deploy`
  - `GET /api/status`
  - `GET /api/logs`
- The inspect flow works end-to-end:
  - Upload ZIP
  - Extract app
  - Locate `config.yaml`
  - Build component inventory
  - Save deployment metadata
- Build flow is implemented:
  - Validates selected host ports
  - Generates runtime Dockerfile + build/deploy compose files dynamically
  - Runs Docker Compose build
  - Exports images and stores artifacts in MongoDB/GridFS
- Deploy flow is implemented:
  - Loads build artifact by `build_id` (or latest by `deployment_id`)
  - Restores images via `docker load`
  - Brings services up with deploy compose
  - Stops previous active deployment if present
  - Persists active runtime state and exposes service URLs/status
- Runtime generation is dynamic (component-driven):
  - Injects `PORT`, `CONFIG_PATH`, and shared peer-port env vars
  - Supports optional Kafka sidecar when `kafka` config exists
- App orchestration flow is implemented with LangGraph:
  - `run_classify -> run_fetch -> run_respond`
  - Uses HTTP/A2A calls between orchestrator, agents, and tools
  - Emits optional Kafka trace events
- Agent and tool service boundaries are implemented as independent FastAPI services.

### Current maturity / practical limitations

- Some integrations are currently demo-level stubs (for example tool/provider behavior may be simplified).
- This is optimized for single-machine local deployment right now.
- Platform is app-agnostic by design, but production hardening (multi-node ops, richer auth, etc.) is not yet the focus.

---

## 2) Architecture Diagram

```mermaid
flowchart LR
  subgraph Operator[Operator]
    UI[Platform Web UI]
  end

  subgraph ControlPlane[Platform Control Plane]
    API[FastAPI platform_service]
    INS[Inspector]
    RT[Runtime Generator]
    CMD[Command Runner]
    REP[Artifact Repository\nMongoDB + GridFS]
    ST[State Store + Logs]
  end

  subgraph Runtime[Deployed App Runtime]
    ORCH[Orchestrator Service]
    CA[Classify Agent]
    FA[Fetch Agent]
    RA[Respond Agent]
    CAL[Calendar Tool]
    IMAP[IMAP Tool]
    DR[Draft Tool]
    K[(Kafka)]
  end

  UI --> API
  API --> INS
  API --> RT
  API --> CMD
  CMD --> REP
  API --> ST
  REP --> CMD

  CMD --> ORCH
  ORCH --> CA
  ORCH --> FA
  ORCH --> RA
  FA --> IMAP
  RA --> CAL
  RA --> DR
  ORCH -. trace .-> K
```

---

## 3) App Flow: From Development to Deployment

### A) Development phase (inside `App/`)

1. Define app contract in `config.yaml`:
   - entrypoint (`orchestrator`)
   - component commands
   - logical service base URLs (no host port hardcoding)
2. Implement services:
   - orchestrator service (`/orchestrate`)
   - generic agent service parameterized by `AGENT_KIND`
   - tool services (`/run`)
3. Implement workflow:
   - Orchestrator graph steps: classify -> fetch -> respond
4. Package App source as ZIP for platform upload.

### B) Platform pipeline phase

1. Inspect:
   - Upload ZIP to Platform
   - Extract + validate config
   - Discover all components
2. Build:
   - Operator assigns host ports for each discovered component
   - Platform generates Dockerfile and compose files dynamically
   - Platform builds Docker images
   - Platform stores image tar files + metadata artifact in MongoDB/GridFS
3. Deploy:
   - Platform retrieves artifact from repository (no source rebuild)
   - Platform restores images
   - Platform runs deploy compose
   - Platform records active deployment and publishes endpoint URLs/status

### C) Runtime request phase (after deploy)

1. User opens deployed app UI (`main_url`).
2. UI submits email payload to orchestrator (`/orchestrate`).
3. Orchestrator executes graph:
   - classify agent call
   - fetch agent call
   - respond agent call
4. Agents call tools via HTTP.
5. Final response + trace steps are returned to UI.

---

## 4) Why Do We Need the Platform?

### Core reasoning

- Separation of concerns:
  - App team focuses on domain logic.
  - Platform handles packaging, deployment, runtime wiring, and operations.
- Repeatable deployment:
  - Build once, store artifact, deploy many times.
  - Deploys are detached from local source tree state.
- App-agnostic control plane:
  - Any app matching config contract can be inspected and deployed.
- Dynamic port orchestration:
  - Avoid hardcoded host ports and reduce collisions.
- Operational visibility:
  - Unified status events, active deployment state, and command logs.
- Safer lifecycle management:
  - Previous deployment is brought down before new one becomes active.

### Without platform (what problems appear)

- Manual Docker build/run scripts become fragile and inconsistent.
- Hardcoded ports cause environment drift and frequent conflicts.
- No durable artifact repository means limited reproducibility.
- Deploying updates requires re-running local ad hoc commands each time.
- Observability and deployment state are spread across terminals/files.

---

## 5) Artifacts: What They Are and What They Do

In this project, an artifact is a deployable/runtime building block with a clear contract.

### Artifact matrix: input, output, runtime environment

| Artifact Type | Concrete Examples | Input | Output | Runtime Environment Needed |
|---|---|---|---|---|
| Agents | `classify`, `fetch`, `respond` (via `agent_service.py`) | HTTP `POST /run` body as `AgentRequest` (`trace_id`, `email`, `context`) | `AgentResponse` JSON (`ok`, `data`, optional `error`) | Python 3.11 service container, `PORT`, `CONFIG_PATH`, `AGENT_KIND`, network access to dependent tools/services |
| Tools | `calendar`, `imap`, `draft`, `get_groq_api` | HTTP `POST /run` with tool-specific payload | Tool result JSON (for example slots, thread, draft text, API key response) | Python 3.11 service container, `PORT`, `CONFIG_PATH`, tool-specific env/secrets, external API/network access if needed |
| Models | `SimpleLLMModel` (Groq-backed provider wrapper) | Prompt text and model settings (`provider`, `model_name`) | Generated text completion (used by classify/respond/draft paths) | Python runtime, outbound network to model provider, `GROQ_API_KEY` or secret-service URL resolution |
| Services | `orchestrator_service`, `agent_service`, tool services | HTTP requests (`/orchestrate`, `/run`, `/health`) | HTTP JSON responses and status health output | FastAPI + Uvicorn, `PORT`, `CONFIG_PATH`, peer service discovery env vars, optional Kafka runtime for trace events |

### Artifact-specific behavior (quick study notes)

1. Agent artifacts
  - `classify`: input email text, output category label (example: `meeting`, `billing`, `general`).
  - `fetch`: input category + email metadata, output fetched thread/context.
  - `respond`: input category + thread + email, output final draft response payload.
2. Tool artifacts
  - `calendar`: input scheduling context, output available time slots.
  - `imap`: input sender/thread hints, output thread summary/context.
  - `draft`: input generation prompt, output drafted response text.
  - `get_groq_api`: input secret lookup request, output API key/secret value response.
3. Model artifacts
  - Not deployed as separate HTTP service in this repo; used as provider wrappers inside app services/tools.
  - Main role: convert prompt input into deterministic/non-deterministic text output.
4. Service artifacts
  - Bind artifact logic to HTTP interfaces so every component is independently deployable and observable.

---

## 6) Repository Deep Dive: What Is Stored

There are two repository concepts to understand:

1. Source code repository (this workspace)
2. Build artifact repository (MongoDB + GridFS managed by Platform)

### A) Source code repository stores

1. App runtime source
  - Orchestrator, agents, tools, model providers, service entrypoints, app web UI.
2. Platform runtime source
  - API layer, inspector, runtime generator, command executor, state store, repository manager, platform web UI.
3. Static configuration contracts
  - App configuration (`App/config.yaml`) for components, service URLs, kafka/model/secrets settings.
  - Platform configuration from platform config module/environment variables.

### B) Artifact repository stores (MongoDB/GridFS)

1. Deployable app runtime artifacts
  - Docker image archives (`docker save` output) in GridFS.
  - Deploy compose payload used to rehydrate runtime (`docker-compose.deploy.yml` text).
2. Deployment metadata
  - `build_id`, `deployment_id`, `entrypoint_id`, `entrypoint_path`.
  - Component list and resolved host port mapping.
  - Image metadata (`service`, `image`, `file_id`).
3. Purpose
  - Enables deploy and rollback without rebuilding source.

### C) System runtime files stored on platform filesystem

1. Generated runtime specs
  - Runtime Dockerfiles and compose files under platform runtime directories.
2. Runtime state snapshots
  - Active deployment state, in-progress operation state, event timeline JSON files.
3. Operational logs
  - Build/deploy command logs used by status/log APIs.
4. Uploaded/extracted app bundles
  - Uploaded ZIPs, extracted app folders, per-deployment metadata.

### D) What this means for study and operations

1. App runtime = business components running as containers.
2. System runtime = platform services + generated orchestration/runtime files + state/log tracking.
3. Configurations are split by responsibility:
  - App config defines what to run.
  - Platform config/runtime defines how and where to run it.

---

## 7) Stage Deep Dive: Build, Package, Repo, Deploy

Use this as the operational lifecycle map.

### Stage 1: Inspect

1. Input
  - Uploaded app ZIP.
2. Core actions
  - Extract ZIP.
  - Locate app root and parse config.
  - Discover entrypoint and component inventory.
3. Output
  - Deployment metadata and discovered components.
4. Failure examples
  - Missing or invalid config.
  - Unsupported ZIP structure.

### Stage 2: Build

1. Input
  - Deployment id + operator-selected host ports.
2. Core actions
  - Validate ports.
  - Generate runtime Dockerfile and compose specs.
  - Run docker compose build.
3. Output
  - Built container images tagged per component.
4. Failure examples
  - Build command non-zero exit.
  - Missing runtime dependencies.

### Stage 3: Package

1. Input
  - Built image tags from build stage.
2. Core actions
  - Export each image as tar archive.
  - Collect deploy compose payload and runtime metadata.
3. Output
  - Portable deployment package units (image tars + metadata payload).
4. Why it matters
  - Decouples deploy from source tree and local build context.

### Stage 4: Repository Publish

1. Input
  - Package outputs from stage 3.
2. Core actions
  - Store image tars in GridFS.
  - Store artifact document in MongoDB (build id, deployment id, components, ports, entrypoint, compose text, file ids).
3. Output
  - Versioned artifact record addressable by build id or latest deployment id.
4. Why it matters
  - Supports reproducible deploy and deterministic rollback.

### Stage 5: Deploy

1. Input
  - Artifact record from repository.
2. Core actions
  - Materialize deploy compose file.
  - Stop previous active project if present.
  - Restore images (docker load).
  - Start services with docker compose up.
  - Save active state and instance map.
3. Output
  - Running app runtime, URLs, per-service status.
4. Failure examples
  - Missing image file id.
  - Compose startup failure.

### Stage 6: Operate and Observe

1. Inputs
  - Active state files + runtime command logs + compose status.
2. Core actions
  - Serve status/events/instances through API.
  - Expose recent log tails.
3. Output
  - Operator-visible health and lifecycle trace.

### One-line stage chain

Inspect -> Build -> Package -> Repo Publish -> Deploy -> Operate.

---

## 8) Quiz Section

## Part A: Quick Recall (Short Answer)

1. What are the two major products in this repository, and what is each responsible for?
2. Which Platform endpoint validates the uploaded app and discovers components?
3. Why does the deploy stage consume repository artifacts instead of rebuilding source?
4. What are the three main orchestrator graph steps in order?
5. Why should `config.yaml` avoid hardcoded host ports in component URLs?
6. What storage technologies are used for build artifacts and image tar files?
7. Which service type is parameterized by `AGENT_KIND`?
8. What does the Platform store in active state after deployment?
9. How does the Platform support service-to-service communication when ports are assigned dynamically?
10. What runtime observability information is exposed to the UI?
11. What is the difference between source repo storage and artifact repo storage in this project?
12. For an `agent` artifact, what is the standard input contract and output contract?
13. Why are model artifacts treated differently from service artifacts in this codebase?
14. In one line each, what is produced by Build, Package, Repo Publish, and Deploy stages?

## Part B: Multiple Choice

1. The best description of Platform responsibility is:
A) Implement email classification prompts
B) Build/deploy/runtime control plane for uploaded apps
C) Replace LangGraph with custom orchestration
D) Store only logs

2. During build, the Platform does NOT primarily:
A) Generate runtime compose files
B) Build Docker images
C) Save artifacts to MongoDB/GridFS
D) Execute business email workflow

3. The orchestrator communicates with agents mainly via:
A) In-process Python imports only
B) Raw TCP sockets
C) HTTP through A2A client
D) SSH

4. A key reason for artifact repository usage is:
A) To avoid ever using Docker
B) To ensure deploy can restore exact built images
C) To replace app config files
D) To remove the need for status APIs

5. Optional Kafka in this project is used for:
A) Storing Docker image layers
B) Browser rendering
C) Trace/event streaming
D) TLS termination

6. Which order is correct for high-level platform flow?
A) Deploy -> Inspect -> Build
B) Inspect -> Build -> Deploy
C) Build -> Deploy -> Inspect
D) Build -> Inspect -> Deploy

7. Which is true about the Platform design?
A) It is tightly coupled to InboxPilot internals
B) It should remain app-agnostic
C) It requires fixed service names with fixed ports
D) It only works without config files

8. `GET /api/status` is mainly for:
A) Returning source code
B) Showing deployment state and instance statuses
C) Generating Dockerfiles
D) Building new images

9. Which pair best maps artifact to contract?
A) Agent -> `POST /run` AgentRequest to AgentResponse
B) Model -> `GET /health` to Docker tar
C) Tool -> GridFS file_id to Kafka event
D) Service -> source zip to compose text only

10. The artifact repository primarily stores:
A) Git commit history
B) Browser local storage values
C) Built image archives + deploy metadata
D) Python bytecode caches only

11. Which stage directly runs `docker load` and `docker compose up`?
A) Package
B) Repo Publish
C) Deploy
D) Inspect

12. Which stage converts images into portable tar artifacts?
A) Build
B) Package
C) Deploy
D) Operate

## Part C: True/False

1. The App orchestrator directly executes all tool logic in-process.
2. The Platform can stop a previous active deployment when deploying a new one.
3. The App and Platform are intentionally separated to improve maintainability.
4. The deploy stage always requires rebuilding images from source.
5. Dynamic env injection helps components discover peer ports.
6. GridFS is used to store Docker image archives for later deploy restore.
7. App and Platform configurations are identical and interchangeable.
8. Package stage happens after Deploy stage.
9. Operate stage primarily exists to expose status and logs.

## Part D: Scenario Questions

1. You upload an app ZIP, but deployment later fails due to missing image restore. Which platform layer should you inspect first and why?
2. Your app team changed business logic but wants deterministic rollback to the previous release. Explain how the current platform architecture supports this.
3. A teammate hardcodes `http://service:8000` everywhere in app config. What breaks in platform-managed deployment, and what is the correct approach?
4. You need to add a new tool component. List the minimum app and platform-contract updates required.
5. A deployment must be reproduced on another machine without source checkout. Which stored repository artifacts are required, and why?
6. Build succeeded, but deploy fails because image archives are missing. Which exact stage likely failed and what should be validated first?

---

## 9) Answer Key

## Part A (expected points)

1. `App/` = business workflow; `Platform/` = generic inspect/build/deploy/operate control plane.
2. `POST /api/inspect`.
3. Reproducibility and portability: deploy exact stored build output, not mutable source state.
4. `run_classify -> run_fetch -> run_respond`.
5. Platform assigns host ports dynamically; hardcoding breaks portability and can conflict.
6. MongoDB + GridFS.
7. Agent service (`agent_service.py`).
8. Build/deploy metadata like project name, runtime root, compose file, entrypoint info, component/port map, log file.
9. Platform injects peer port env vars (for dynamic service URL resolution).
10. Active deployment info, current operation, events timeline, per-instance service state, recent logs.
11. Source repo stores code/config; artifact repo stores built runtime assets and deploy metadata.
12. Input is `AgentRequest` over `POST /run`; output is `AgentResponse` JSON.
13. Models are provider wrappers used by services/tools; they are not standalone HTTP runtime components here.
14. Build: container images; Package: image tar + metadata bundle; Repo Publish: persisted artifact record/files; Deploy: running containers and active state.

## Part B

1. B
2. D
3. C
4. B
5. C
6. B
7. B
8. B
9. A
10. C
11. C
12. B

## Part C

1. False
2. True
3. True
4. False
5. True
6. True
7. False
8. False
9. True

## Part D (sample quality answers)

1. Check repository/artifact layer first (`store_build_artifact`, `restore_images_from_artifact`) because missing/invalid GridFS image objects break deploy restore.
2. Rollback is supported by loading previous artifact (`build_id`) from repository and redeploying exact image set + compose payload.
3. Hardcoded host ports prevent platform-controlled port assignment and break flexibility. Use host-only logical URLs and resolve ports from injected runtime env/config.
4. Add tool entry in `config.yaml` (`tools` + `components` command), implement tool service endpoint, ensure dependencies/env are declared; platform auto-discovers component via inspect/build.
5. Need stored image archives (GridFS), deploy compose payload, entrypoint/component metadata, and port mapping so runtime can be reconstructed exactly.
6. Package or Repo Publish path likely failed; validate image export logs, GridFS file ids, and artifact document image references before rerunning deploy.

---

## 10) Self-Study Drill (5-minute routine)

1. Re-draw the architecture from memory in 60 seconds.
2. Recite inspect -> build -> deploy pipeline without notes.
3. Explain artifact repository value in 3 sentences.
4. Explain orchestrator runtime request path in 4 steps.
5. Answer 8 MCQs under 3 minutes and review only wrong answers.
