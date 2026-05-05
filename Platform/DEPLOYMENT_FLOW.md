# Platform Deployment and Scaling Flow

This document describes how the Platform builds, deploys, and scales services in the pod model.

## 1) Inspect
- The platform accepts an app zip and extracts it under Platform/data/deployments/<deployment_id>.
- It locates config.yaml and validates:
  - No hardcoded ports in service URLs.
  - Kafka config is present and uses the kafka service host.
- Component metadata is derived from config.yaml:
  - app, agents, tools determine which components exist.
  - components section provides command, env, and depends_on.

## 2) Build
- The platform generates runtime files under Platform/data/runtime/<deployment_id>:
  - Dockerfile
  - docker-compose.build.yml
  - docker-compose.deploy.yml
  - .platform/pod_entrypoint.sh
  - .platform/pod_supervisor.sh
- Components are assigned to pods using a least-loaded placement.
- Each pod receives a POD_COMPONENTS list so it only starts its assigned components.
- Images are built with docker compose build and stored in the artifact repository (Mongo GridFS).

## 3) Deploy
- The platform restores images from the build artifact.
- It starts infrastructure services (Kafka if defined) and then starts pod containers.
- Only pod-1 exposes the host port for the HTTP entrypoint.
- The dispatcher endpoint routes external requests to pod-1.

## 4) How service code is picked up
- The command for each component is defined in config.yaml:
  - components.<id>.command is used if present.
  - If missing, defaults are used (for example python -m app.agents.<id>).
- The platform injects CONFIG_PATH=/app/config.yaml into every component process.
- If a component is the HTTP entrypoint, it also gets PORT set.

## 5) PID tracking in a pod
- Each pod container runs /app/.platform/pod_entrypoint.sh.
- For every component process that belongs to the pod, the entrypoint:
  - starts the process in the background
  - captures its PID
  - appends the PID to /app/.platform/pids/<component_id>.txt
- This provides a simple PID ledger for demo-grade scaling.

## 6) Scaling (per service)
- Scaling is per component, not per pod.
- The API accepts component_id and replicas.
- Replicas can be zero for demo purposes.
- Scale up:
  - The platform selects the pod with the fewest services.
  - It executes /app/.platform/pod_supervisor.sh start <component_id> inside that pod container.
  - The supervisor starts the component and records its PID.
- Scale down (demo-grade, can reach zero):
  - The platform selects a pod that has more than one instance of that component.
  - It executes /app/.platform/pod_supervisor.sh stop <component_id> inside that pod container.
  - The supervisor kills the most recent PID for that component.

## 7) Operational notes
- Kafka support remains available and is started when declared in config.yaml.
- The pod model keeps all services inside a finite number of pod containers.
- Scale down is process-kill based and not safe for production; it is intended for demo use only.
