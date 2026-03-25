---
title: "InboxPilot -- Agentic AI on a PaaS"
subtitle: "Hackathon 2: Platform-Application Independence"
author: "Drishti IAS"
date: 2026-03-25
theme: "Madrid"
colortheme: "dolphin"
fonttheme: "structurebold"
fontsize: 11pt
aspectratio: 169
toc: false
section-titles: false
header-includes:
  - \usepackage{booktabs}
  - \setbeamertemplate{navigation symbols}{}
  - \setbeamertemplate{footline}{\hfill\insertframenumber/\inserttotalframenumber\hspace{2mm}\vspace{2mm}}
---

## The Core Idea

- The **platform** is a generic runtime that can host *any* agentic AI application
- The **application** (InboxPilot) is one specific workload running on this platform
- Neither depends on the other's internals

## What Is the Platform?

- **Supervisor (Master Node)** -- coordinates the lifecycle
- **Kafka Message Bus** -- asynchronous inter-agent communication
- **Repository Server** -- stores and serves application topology
- **Agent-Node Runtimes** -- generic workers that receive tasks
- **Docker Compose Networking** -- container orchestration

## What Is the Application?

- **InboxPilot** -- an agentic AI email assistant
- Three domain agents: Fetch, Classify, Respond
- A LangGraph orchestration graph
- Domain-specific tools (IMAP, calendar, drafts)
- Its own data models, CLI, and configuration

## How They Are Decoupled

\small

| Concern              | Platform Handles             | Application Handles           |
|----------------------|------------------------------|-------------------------------|
| Service discovery    | Kafka topics, repo-server    | Agent Card capabilities       |
| Messaging            | Kafka produce/consume        | A2A JSON-RPC payloads         |
| Container lifecycle  | Docker Compose, health checks| Uvicorn startup, `/health`    |
| Topology             | Repo-server serves config    | App registers its agents      |
| Scaling              | Replicate containers         | Stateless agent design        |

## Why This Matters

- **Swap the application**: replace InboxPilot with any A2A-compliant app
- **Swap the platform**: run agents standalone, on Kubernetes, or serverless
- The contract is just: HTTP + JSON-RPC + Agent Cards

## What the Platform Requires from Any Application

1. **A2A-compliant services** -- each agent must expose:
   - `GET /.well-known/agent.json` (Agent Card)
   - `GET /health` (liveness probe)
   - `POST /a2a` (JSON-RPC 2.0 dispatcher)

2. **A topology definition** -- agent names registered in the repo-server

3. **Kafka compatibility** -- agents subscribe to `master-events`

4. **Containerization** -- each agent packaged with a `Dockerfile`

5. **Stateless design** -- agents receive all context in the task payload

## Minimal Agent Card Example

```json
{
  "name": "MyAgent",
  "description": "Does something useful",
  "version": "1.0.0",
  "url": "http://my-agent:8001",
  "capabilities": [{
    "name": "my_task",
    "description": "Process a task",
    "input_schema": { },
    "output_schema": { }
  }]
}
```

## Startup Flow

\small

```
1. docker compose up
2. Zookeeper starts -> Kafka starts
3. repo-server starts (serves topology)
4. Supervisor boots:
   a. Connects Kafka producer
   b. Pulls topology: GET /config/inboxpilot
   c. Broadcasts topology on 'master-events'
5. Agent-nodes boot:
   a. Connect Kafka consumers
   b. Subscribe to 'master-events'
   c. Receive topology -> ready for tasks
```

## Runtime Flow (Task Execution)

\small

```
1. User: POST /execute on Supervisor
2. Supervisor: publishes task to Kafka 'master-events'
3. Agent-nodes: receive task from Kafka
4. Agent-nodes: execute domain logic
5. Agent-nodes: publish result to 'orchestrator-events'
6. Supervisor: aggregates results
7. User: receives response
```

## Level 1: Platform Orchestration (Kafka + Supervisor)

- Supervisor is the **master node**
- Pulls application topology from the repo-server
- Broadcasts instructions over Kafka topics
- Agent-nodes are **generic workers** that react to messages

## Level 2: Application Orchestration (LangGraph)

- LangGraph `StateGraph` defines the email processing pipeline
- Four nodes: `fetch -> classify -> respond -> advance`
- Conditional routing based on email classification
- Each node calls a remote A2A service via HTTP

## How They Interact

- Platform provides the *infrastructure* (messaging, discovery, containers)
- Application provides the *logic* (graph, routing, LLM calls)
- Platform does not know about email; application does not know about Kafka

## Platform Configuration

**Docker Compose** -- six services on a `platform` bridge network:

\small

| Variable                     | Purpose                      |
|------------------------------|------------------------------|
| `KAFKA_BOOTSTRAP_SERVERS`    | Broker address               |
| `REPO_URL`                   | Topology repository          |
| `ROLE`                       | Master / Worker              |
| `NODE_ROLE`                  | orchestrator / classify / fetch |

\normalsize

**Repository Server** -- serves topology at `GET /config/{app_name}`

## Application Configuration

**`config.yaml`** has seven sections:

- `app` -- mode (demo/production), version
- `email` -- IMAP host, credentials, fetch settings
- `calendar` -- provider, meeting duration, preferred hours
- `agents` -- LLM model, temperature, thresholds per agent
- `memory` -- persistence path, auto-save, retention
- `logging` -- level, trace file, agent thought visibility
- `security` -- blocked domains, attachment limits, HTML sanitization

All sensitive credentials via `.env` or environment variables.

## Session Isolation

- Every pipeline run gets a unique `session_id`
- All state is scoped to this session
- No shared mutable state between concurrent runs

## Stateless Agents and Kafka Fan-Out

**Stateless agents:**

- Each agent service receives all context in the request
- No in-memory session storage inside agents
- Multiple requests handled concurrently by Uvicorn async workers

**Kafka fan-out:**

- Consumer groups enable parallel processing
- Multiple agent-node instances share the same `group_id`
- Kafka distributes messages across available consumers

## Scaling for Multiple Users

- Add more agent-node replicas in `docker-compose.yml`
- Each replica handles a share of the Kafka partition load
- Supervisor can queue multiple pipeline runs concurrently

\small

```
User A ---> Supervisor ---> Kafka ---> Agent-1
User B ---> Supervisor ---> Kafka ---> Agent-2
User C ---> Supervisor ---> Kafka ---> Agent-3
```

## How InboxPilot Registers on the Platform

1. Topology registered in the repo-server:

\small

```json
{
  "agents": 6, "models": 4, "tools": 10,
  "topology": ["classify", "fetch", "respond"]
}
```

\normalsize

2. Each agent service starts and exposes A2A endpoints

## How InboxPilot Executes on the Platform

1. Supervisor pulls InboxPilot's topology on boot
2. Broadcasts to agent-nodes via Kafka
3. When a user triggers a run:
   - The LangGraph graph calls each agent via A2A JSON-RPC
   - Agent services process tasks independently
   - Results flow back through the graph

## What the Application Gets from the Platform

- **Automatic service discovery** via repo-server
- **Reliable messaging** via Kafka (with retries)
- **Health monitoring** via standardized `/health` endpoints
- **Container isolation** via Docker networking
- **Horizontal scaling** by adding container replicas

## Key Takeaways

1. **Platform and application are independent**
   - Platform: Kafka + Supervisor + repo-server + generic runtimes
   - Application: domain agents + LangGraph + LLM logic

2. **The contract is A2A**
   - Agent Cards for discovery, JSON-RPC 2.0 for tasks, HTTP for transport

3. **Concurrency is built-in**
   - Session isolation, stateless agents, Kafka fan-out

4. **Any A2A-compliant app can run on this platform**

5. **InboxPilot is the proof-of-concept**
   - Never sends email automatically -- human approval required

## Thank You

**Links and Resources:**

- **Google A2A Protocol**: `developers.google.com/agent2agent`
- **LangGraph**: `langchain-ai.github.io/langgraph`
- **Groq**: `console.groq.com` (free API key)
- **Apache Kafka**: `kafka.apache.org`
