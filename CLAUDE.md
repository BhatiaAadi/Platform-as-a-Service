# Platform Architecture — Pod Model

## Pod Concept

A **pod** is a compute node — a single machine that runs multiple service containers (artifacts) together.
The system is distributed: you configure a limited number of pods when building and deploying an app,
and each pod runs ALL components (artifacts) co-located on the same machine.

### How it works

1. **Build phase**: The platform inspects the uploaded app zip, identifies all components (agents, tools, orchestrator),
   and generates a Docker Compose file with ALL services for ALL pods.
   - With `pod_count=1`: services are named `orchestrator`, `tool-email`, `agent-classify`, etc.
   - With `pod_count=3`: services are named `orchestrator-pod1`, `tool-email-pod1`, `agent-classify-pod1`,
     `orchestrator-pod2`, `tool-email-pod2`, ..., `orchestrator-pod3`, etc.
   - Each pod gets unique sequential host ports (pod1: base_port, pod2: base_port+1, pod3: base_port+2).
   - Only the first pod of an HTTP-exposed service maps to a host port in Docker.

2. **Deploy phase**: All pods are started together via `docker compose up -d`.
   Inside each pod, all containers run normally — dependencies are installed during the build phase
   (Docker image contains all requirements), and containers communicate via Docker DNS (service names).

3. **Runtime**: A round-robin request dispatcher distributes incoming requests across pods
   (via `http://localhost:<port>` for each pod's entrypoint).

### Pod assignments

The backend tracks which services run in which pod in `pod_assignments`:
```json
[
  {"id": "pod-1", "index": 0, "services": [
    {"component_id": "orchestrator", "service_name": "orchestrator-pod1", "pod_index": 0, "status": "running"},
    {"component_id": "tool-email", "service_name": "tool-email-pod1", "pod_index": 0, "status": "running"}
  ]},
  {"id": "pod-2", "index": 1, "services": [...]}
]
```

### UI

- **Deploy tab**: Shows pod topology — which components are in each pod.
- **Status tab**: Shows pod assignments with live service status (queried from Docker).
- **Deployments tab**: Lists all builds with select/deploy actions.

### Scaling

- **Pod scaling** (via pod count in build): Changes the number of compute nodes. Regenerates compose files.
- **Per-component scaling**: Scales a specific service within existing pods via `docker compose up --scale`.

## Key Files

- `Platform/platform_service.py` — FastAPI API endpoints (inspect, build, deploy, scale, status)
- `Platform/platform_core/runtime.py` — Docker Compose file generation, pod service specs, port mapping
- `Platform/platform_core/lifecycle.py` — MasterLifecycleManager coordinates bootstrap, pod workload assignment
- `Platform/platform_core/inspector.py` — Parses config.yaml, builds component list
- `Platform/platform_core/repository.py` — GridFS artifact storage, image export/import
- `Platform/platform_core/commands.py` — Docker command execution wrappers
- `Platform/platform_core/config.py` — Directory paths, MongoDB config
- `Platform/web/` — Vanilla JS/HTML/CSS frontend

## Pod Loop Order (Critical)

In `runtime.py:compose_service_specs()`, the loop order MUST be:
```python
for pod_idx in range(pod_count):      # outer: iterate pods
    for comp in components:            # inner: all components per pod
```
This ensures all components are grouped per pod. Reversing the loops would make each component
its own independent service, breaking the pod model.
