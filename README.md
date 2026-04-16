# InboxPilot Agentic AI

This repository contains two separate but connected systems:

1. Platform (`Platform/`): a generic deployment control plane.
2. App (`App/`): the InboxPilot agentic email workflow application.

The Platform is designed to run uploaded apps from configuration, while the App contains the domain logic for processing emails.

## What The Platform Does

The Platform is a build-and-deploy service with a web UI. It lets an operator:

1. Upload an app zip.
2. Inspect the app's `config.yaml` to discover components.
3. Assign host ports for each discovered component.
4. Build Docker images for all components.
5. Store deployable artifacts in MongoDB/GridFS.
6. Deploy from stored artifacts (not from source rebuild).
7. Monitor status, service states, and logs in near real time.

In short: the Platform turns uploaded app source into a repository-backed, runnable multi-service deployment.

## Platform Architecture

### 1) API + UI Layer

- `Platform/platform_service.py` hosts FastAPI endpoints and serves `Platform/web/index.html`.
- UI flow is `inspect -> build -> deploy`, plus polling for `/api/status` and `/api/logs`.

Core endpoints:

- `POST /api/inspect`: validates zip, extracts it, finds `config.yaml`, returns discovered components.
- `POST /api/build`: generates runtime files, runs Docker build, stores artifact into MongoDB.
- `POST /api/deploy`: restores images from artifact store, runs Docker Compose up.
- `GET /api/status`: returns deployment state + instance status.
- `GET /api/logs`: returns recent command logs.

### 2) Inspection and Config Layer

- `Platform/platform_core/inspector.py` enforces app config contracts.
- It rejects hardcoded ports in service URLs so host-port mapping stays platform-driven.
- It builds a canonical component list from:
	- `app` section (orchestrator metadata)
	- `agents` section
	- `tools` section
	- `components` section (command/env/depends_on)

### 3) Runtime Spec Generation Layer

- `Platform/platform_core/runtime.py` generates:
	- deployment Dockerfile
	- `docker-compose.build.yml`
	- `docker-compose.deploy.yml`
- All compose service specs are generated dynamically from inspected components.
- The Platform injects environment variables like `PORT` and shared component port envs.
- Optional Kafka service is appended automatically when `config.yaml` contains a `kafka` section.

### 4) Command Execution Layer

- `Platform/platform_core/commands.py` runs shell commands (`docker compose`, `docker save`, `docker load`) and writes logs.
- Non-zero exit codes are surfaced as API errors.

### 5) Artifact Repository Layer

- `Platform/platform_core/repository.py` stores build artifacts in MongoDB.
- Image tar files are stored in GridFS.
- Metadata stored with each artifact includes:
	- build/deployment IDs
	- component and port mapping
	- entrypoint info
	- deploy compose payload
- Deploy consumes these stored artifacts and restored images.

### 6) State + Observability Layer

- `Platform/platform_core/state_store.py` maintains:
	- `active.json` (current active deployment)
	- `current.json` (in-progress operation)
	- `status.json` (event stream)
- UI status panels are built from this state plus `docker compose ps` snapshots.

### Platform Data Flow

1. Upload zip -> inspect config -> resolve components.
2. Build -> generate runtime files -> docker compose build.
3. Export images -> save to GridFS + artifact metadata.
4. Deploy -> fetch artifact -> docker load images -> compose up.
5. Track state/events/logs -> expose to UI.

## What The App Does

The App is an email-response automation workflow that:

1. Classifies inbound email (`meeting`, `billing`, or `general`).
2. Fetches related thread context from IMAP tool.
3. Generates a reply draft that includes an available calendar slot.
4. Returns the final response and a trace of workflow steps.

The App is intentionally split into independently runnable services (orchestrator, agents, tools).

## App Architecture

### 1) Orchestration Layer

- `App/inboxpilot/orchestrator.py` builds a LangGraph state machine:
	- `run_classify` -> `run_fetch` -> `run_respond`
- Each node calls a shared platform Kafka interface library (`call_agent`, `call_tool`).
- Workflow events are emitted to a Kafka trace topic.

- `App/inboxpilot/services/orchestrator_service.py` exposes:
	- `POST /orchestrate`
	- `GET /health`
	- `GET /` (serves app UI)

### 2) Agent Layer

- `App/inboxpilot/services/agent_service.py` is a generic service process parameterized by `AGENT_KIND`.
- Implementations:
	- `ClassifyAgent`: LLM-based label selection.
	- `FetchAgent`: calls IMAP tool and returns thread context.
	- `RespondAgent`: calls Calendar + Draft tools and validates that selected slot text appears in the reply.

### 3) Tool Layer

Dedicated tool services run as Kafka workers and process tool RPC calls:

- `calendar_service.py` -> `CalendarTool` (available slots)
- `imap_service.py` -> `ImapTool` (thread summary)
- `draft_service.py` -> `DraftTool` (LLM draft generation)

### 4) Model Provider Layer

- `App/inboxpilot/model_providers/simple_llm.py` wraps Groq chat model usage.
- API key resolution uses `GROQ_API_KEY` from environment.

### 5) Configuration Contract

- `App/config.yaml` defines:
	- app identity and entrypoint
	- logical agent/tool service names
	- Kafka config
	- component runtime commands
	- per-component env and dependencies

This file is the handshake contract between App and Platform.

### 6) App UI Layer

- `App/web/index.html` is a lightweight client that sends test email payloads to `/orchestrate`.
- It renders final reply and serialized step trace for debugging/demo use.

## End-To-End System Architecture

1. Operator deploys App through Platform UI.
2. Platform runs all App components as separate container services.
3. App orchestrator receives email input from App UI.
4. Orchestrator calls agents via platform Kafka interface.
5. Agents call tools via platform Kafka interface.
6. Respond agent generates final draft and enforces slot inclusion rule.
7. Orchestrator returns final response + trace.

## Repository Layout

- `App/`: app source, app config, app UI.
- `Platform/`: deployment control plane, runtime/artifact management, platform UI.
- `run.sh`: local startup helper (ensures MongoDB and runs Platform service).
- `docker-compose.yml`: optional containerized platform + MongoDB startup.

## Quick Start

```bash
bash run.sh
```

Then open:

- Platform UI: `http://localhost:8080`

Deploy flow:

1. Zip `App/`.
2. Upload zip in Platform UI.
3. Inspect, set ports, build, deploy.
4. Open deployed app `main_url` from Platform status.

## Notes

- The Platform is generic and should not contain app-specific business logic.
- The App uses Kafka for all internal service-to-service communication.
- Current tool implementations are demo stubs and can be replaced with real integrations.
