# Complete Architecture & Engineering Guide for Custom AI PaaS

## 1. Introduction: What is this Platform?
This system is a **Platform-as-a-Service (PaaS)** built specifically for deploying, orchestrating, and scaling multi-agent AI ecosystems. 
Instead of hardcoding APIs and point-to-point connections between different microservices (e.g., an email fetcher calling a classifier via HTTP), this architecture decouples the **Infrastructure** from the **Application Logic**. 

You provide the specific domain AI logic (e.g., "InboxPilot" or a "Support Bot") in a simple `core/` folder. The platform autonomously generates universal worker containers, configures an async message bus (Kafka), handles network topology, and triggers directed acyclic graphs (DAGs) of AI execution.

---

## 2. Platform Architecture Diagram

```mermaid
graph TD
    Client([User/Client Terminal]) -->|1. POST /execute| Sup[Supervisor Node]
    
    subgraph Platform Infrastructure
        Repo[Configuration Repo-Server] -.->|Boot: Provides Topology| Sup
        
        Sup -->|2. Master Event Broadcast| Kafka[(Apache Kafka Message Bus)]
        Zoo[Zookeeper] -.->|Cluster Sync| Kafka
    end

    subgraph Generic Runtimes
        Kafka <-->|3. Pub/Sub| Orch[Orchestrator Node]
        Kafka <-->|3. Pub/Sub| RA1[Runtime Agent 1<br/>Role: Classify]
        Kafka <-->|3. Pub/Sub| RA2[Runtime Agent 2<br/>Role: Fetch]
        Kafka <-->|3. Pub/Sub| RA3[Runtime Agent 3<br/>Role: Respond]
    end
    
    subgraph Domain Logic Injection
        Core[core/ App Logic] -.->|Dynamically Loaded| Orch
        Core -.->|Dynamically Loaded| RA1
        Core -.->|Dynamically Loaded| RA2
        Core -.->|Dynamically Loaded| RA3
    end
```

---

## 3. The Docker Containers: What Are We Running?

When `docker-compose up` is executed, 6 specific containers are provisioned. Here is deeply what each uncovers:

### 1. `zookeeper` (Confluent cp-zookeeper)
- **Role**: State and configuration manager for the Kafka cluster. It ensures Kafka brokers stay synchronized and handles leader election.

### 2. `kafka` (Confluent cp-kafka)
- **Role**: The high-throughput, low-latency asynchronous message broker.
- **Inside the Container**: Creates persistent append-only logs structured into "Topics" (e.g., `master-events`). It holds the queues of state messages passed between agents.

### 3. `repo` (inboxpilot-agentic-ai-repo)
- **Role**: The centralized "Source of Truth" for the application's configuration.
- **Inside the Container**: A lightweight FastAPI web server. When pinged at `/config/inboxpilot`, it returns the JSON schema dictating how many models, agents, and tools are required, along with the node topology list (e.g., `["classify", "fetch", "respond"]`).

### 4. `supervisor` (inboxpilot-agentic-ai-supervisor)
- **Role**: The Master Control Plane. 
- **Inside the Container**: It boots up, queries the `repo` to figure out what application it is supposed to be hosting today. It constructs the workflow routing (the DAG). It exposes an HTTP REST endpoint (`/execute`) for users to trigger workflows, translating synchronous requests into asynchronous Kafka events.

### 5. `runtime-orch` & `runtime-agent-*` (Universal Worker Nodes)
- **Role**: Identical "Blank Slate" environments dynamically assigned a job at runtime.
- **Inside the Container**: Instead of baking the `classify` code into a specific Docker image, we boot a **Universal Shell** container using `Dockerfile.base`. 
  - **The Magic Check**: When the container boots, it reads an environment variable injected by docker-compose, such as `NODE_ROLE=classify`. 
  - **Dynamic Loading**: It uses Python's `importlib` to look at the injected `core/` folder, find the `classify` agent code, and load it into memory. It then attaches itself to Kafka, waiting for messages meant for a "classifier".

---

## 4. The Flow of Execution (How a payload travels)

Below is the step-by-step advanced lifecycle of what happens when you type:
`curl -X POST http://localhost:5001/execute -d '{"task": "Please read my email..."}'`

### Phase 1: Ingestion & Verification
1. The **Supervisor** receives the POST request.
2. It wraps the raw JSON payload into a strictly typed `state.py` Pydantic model (the Graph State).
3. The Supervisor publishes this state onto the Kafka topic `master-events` with an event tag like `task_request`.
4. The HTTP connection is instantly closed and returns an acknowledgment `{"status": "broadcasted"}` to the user. From here on, everything is asynchronous.

### Phase 2: Broker Distribution (The Role of Kafka)
1. Kafka holds the `task_request` message securely inside its partition. Even if the entire rest of the network crashes at this exact second, Kafka saves the message onto disk so the task is not lost.
2. All **Runtime Agents** actively ping Kafka asking: *"Is there any new message for me?"* (Consumer Polling).
3. The node with `NODE_ROLE=classify` detects the newly published state and claims the message from the queue.

### Phase 3: Agent Execution
1. The `classify` runtime pulls the user's task.
2. Using its assigned domain logic (pulled from `core/agents/classify_agent.py`), it processes the prompt against an LLM to categorize the intent.
3. It MUTATES the overarching Platform State (e.g., setting `state.intent = "needs_polite_response"`).
4. The `classify` agent publishes the newly updated State back into Kafka onto the next topic (or back to the supervisor to route to the next agent).

### Phase 4: DAG Routing & Completion
1. The newly updated State triggers the next node in the topology array (e.g., `fetch` -> `respond`).
2. Tools are isolated (e.g., `core/tools/imap_tool.py`), preventing one agent from modifying another's capability.
3. Once the final step is evaluated, the system reaches the termination node, logging the completed state or notifying an external webhook.

---

## 5. Advanced Highlight: True "PaaS" Domain Interchangeability 

The most advanced feature of this architecture is how it achieves PaaS elasticity.

If you want to swap out your custom Inbox AI for a completely different Application (e.g., a Database Query AI), **you never touch the Dockerfiles or the Platform infrastructure.**

1. Delete everything inside `core/`.
2. Write a new model (`core/models.py`), a new state router (`core/state.py`), and two new agent files (`core/agents/sql_writer.py`, `core/agents/db_executor.py`).
3. Update to the Repo-Server config json: `topology: ["sql_writer", "db_executor"]`.
4. When `docker-compose up --build` runs, the generic `runtime-agent` containers spin up, see their new environment variables (`NODE_ROLE=sql_writer`), dynamically ingest your new scripts, and your system flawlessly re-maps itself into a completely different SaaS product. 

This guarantees infinite horizontal scaling. Have 100,000 emails? Spin up 50 replicas of the `runtime-agent` passing `NODE_ROLE=classify`. Kafka will perfectly load-balance the messages across all 50 identical containers without code modification.
