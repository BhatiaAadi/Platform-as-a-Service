# InboxPilot Agentic AI

This repository now runs as a simulated multi-tenant platform:

- `platform_sdk/`: shared SDK with telemetry, namespaced state, mock/Kafka broker settings, and base classes.
- `Platform/`: master/worker orchestration, centralized observability, and the web/API control plane.
- `App/` and `App 2/`: InboxPilot app artifacts declared through class-path-based `config.yaml` files.

## Refactored Architecture

### Phase 1: Observability

- Central telemetry is written to `Platform/data/telemetry/events.jsonl`.
- Every event uses a structured JSON schema with:
  - `timestamp`
  - `component_type`
  - `tenant_id`
  - `node_id`
  - `message`
  - `status`
- `Platform/observability/platform_monitor.py` can filter and stream telemetry.

### Phase 2: SDK Extraction

- App-local transport logic has been replaced by `platform_sdk/`.
- `LocalMockManager` supports offline execution and tests.
- Base classes:
  - `BaseAgent`
  - `BaseService`
  - `BaseTool`
- App configs now declare class paths directly instead of shell commands.

### Phase 3-5: Platform Orchestration

- `Platform/master_node.py` manages artifacts, placements, deployments, and scaling.
- `Platform/worker_node.py` extracts app zip artifacts and dynamically loads classes with `importlib`.
- Deployments are tenant-scoped and run through the SDK broker.
- Scaling adds more component replicas across the worker pool.

## Running The Platform

```bash
./run.sh
```

This starts the refactored FastAPI control plane with the master/worker runtime.

Default UI:

- `http://localhost:8080`

## Running Observability

```bash
python Platform/observability/platform_monitor.py --follow
```

Useful filters:

- `--tenant-id tenant-a`
- `--node-id worker-1`
- `--service classify`
- `--status running`

## Testing

```bash
python -m pytest -q tests
```

The tests cover:

- telemetry ingestion and filtering
- local mock broker behavior
- namespaced state isolation
- master/worker deployment, tenant isolation, and scaling flow
