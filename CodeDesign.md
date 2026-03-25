## App
The app has 4 artifacts:
Models (LLM/Cloud APIs), Tools, Services, Agents.

The app has 4 top-level folders:
Models/, Tools/, Services/, Agents/.

Each artifact has a base class for uniform behavior.
Concrete agents/tools/models inherit from these base classes.

Each artifact runs as a separate Docker image.

A docker-compose.yml defines the instances. One image can be reused with different env vars
to create multiple agent instances (e.g., classify vs respond). Same for tools/models.

There is an orchestrator agent in orchestrator.py with the main logic (LangGraph-style flow).
It runs as its own Docker image called orchestrator.

The orchestrator is the main entry point for the app.

Each container exposes ports as needed; the Platform decides host-port mappings.
Agents communicate via a2a. Tool images may host an MCP server if needed.
The app has a config.yaml that lists agents/tools and their base URLs (no ports).

The Platform builds the Docker images; the app code must work on python:3.11-slim.

The app includes a web UI served by the app itself (not the Platform). The UI lets you
submit a dummy email and shows the response plus a trace of tools/models called.

## Platform
The Platform is a generic deployment UI/runner for many apps. It is not coupled to any
single app. It runs first and accepts app uploads.

Platform UI flow:
1) Upload a zip of the app (e.g., the App folder).
2) Platform reads the app's config.yaml to detect agents/tools and their names.
3) Platform asks for host ports for each detected agent/tool and the orchestrator.
4) Platform builds and deploys the app with docker compose.

The UI is minimal and clean (React, minimal overhead).

The Platform deploys all instances with the chosen ports and runs the app containers.

The Platform can integrate with Kafka for logging/status if needed.

The Platform handles build and port exposure; the app must declare services properly.

These are the module expectations for the app (loose guidance):

Part I: Foundation and Repository Structure
Focus: Establishing the structural blueprint and reproducible base environments.
• Initialize a modular repository structure: inboxpilot/, services/, scripts/, a2a/.
• Define core data schemas (inboxpilot/models.py, inboxpilot/state.py) using Pydantic.
• Centralize system parameters in config.yaml.

Part II: Infrastructure and Agent Runtimes
Focus: Provisioning the environment, defining discrete tools, and bootstrapping agent logic.
• Provision and configure the target Linux server.
• Develop discrete tools in inboxpilot/tools/ (calendar, imap, search) as isolated modules.
• Develop agent logic in inboxpilot/agents/ (classify, fetch, respond) with LangGraph-style flow.

Part III: Build, Package, Deploy and Test
Focus: Component isolation and local validation.
• Deploy agents locally as isolated endpoints.
• Validate each agent API (FastAPI or sockets) before orchestration.

Part IV: Orchestration, Master Node and Communications
Focus: System bootstrapping and inter-agent networking.
• Configure a2a handlers and integrate Kafka for event routing and state sync.
• Define the system topology and networking in a root docker-compose.yml (inside the App).
• Final bootstrap: docker-compose up --build


Modules should exist, but exact function details can be loose and updated as needed.

Make the code simple and concise. Use comments sparingly (only for non-obvious logic).
Avoid dummy fallbacks; prefer real errors for debugging. No test scripts needed.
Keep the code neat.

I want a single run.sh to start the Platform. The Platform UI then asks for the app zip
and prompts for ports for each agent/tool. Assume one machine only.
