# Agentic AI Platform - Technical Report

## 1. Executive Summary
The **Agentic AI Platform** is a scalable, generic deployment control plane designed to host, build, and orchestrate agentic workflow applications. By providing a robust infrastructure, the platform allows operators to upload any agentic application—composed of diverse artifact types like **Agents**, **Tools**, and **Orchestrators**. 

Once uploaded, the platform automatically parses the configuration, creates customized Docker images for each distinct artifact type, and deploys them as cohesive, multi-service "Pods". The primary focus of our project is building this underlying platform, which seamlessly turns uploaded app source code into a repository-backed, runnable, and observable distributed system.

## 2. System Architecture

The architecture is explicitly decoupled into the **Platform Layer** (what we are building) and the **Agentic App Layer** (the payload uploaded to the platform).

```mermaid
graph TD
    subgraph Platform Control Plane
        UI[Platform Web UI]
        API[FastAPI Endpoints]
        State[State Store & Events]
        Lifecycle[Lifecycle Manager]
        
        UI -->|Upload, Build, Deploy| API
        API <--> State
        API <--> Lifecycle
    end

    subgraph Platform Build & Deployment Engine
        Inspector[App Inspector]
        Runtime[Runtime Spec Generator]
        Commands[Docker Command Executor]
        Repo[(Artifact Repository<br>MongoDB / GridFS)]
        
        API --> Inspector
        API --> Runtime
        API --> Repo
        Lifecycle --> Commands
        Runtime --> Repo
    end

    subgraph Uploaded Agentic App / Pods
        Orchestrator[App Orchestrator]
        Agents[Agent Services<br>Classify, Fetch, etc.]
        Tools[Tool Services<br>IMAP, Calendar, etc.]
        
        Orchestrator <--> Agents
        Agents <--> Tools
    end
    
    Commands -.->|Builds Images & Runs Containers| Uploaded Agentic App / Pods
    Inspector -.->|Reads config.yaml| Uploaded Agentic App / Pods
```

### 2.1 Platform Components
- **API & UI Layer:** Exposes endpoints (`/inspect`, `/build`, `/deploy`) to manage the lifecycle of an uploaded app. The Web UI serves as the operator's dashboard.
- **Inspection & Config Layer:** Validates the uploaded application structure against a predefined contract (`config.yaml`), discovering specific components (Agents, Tools, Orchestrator) to containerize.
- **Runtime Spec Generation:** Dynamically generates Dockerfiles and `docker-compose` specifications. It assigns host ports and manages the "Pod" model to scale applications.
- **Artifact Repository:** Utilizes MongoDB and GridFS to persistently store the generated Docker image artifacts and deployment metadata.
- **Command Execution & Lifecycle:** Executes system-level Docker operations (`build`, `save`, `load`, `up`) and continuously monitors the running containers.

### 2.2 Uploaded Agentic Artifacts
- **Orchestrator:** Manages the state machine and workflow logic, delegating sub-tasks.
- **Agents:** LLM-powered services that independently handle cognitive tasks (e.g., classification, extraction).
- **Tools:** Specialized executor services (e.g., Database lookup, Email fetching) that perform actions on behalf of agents.

---

## 3. Team Structure & Individual Contributions

To construct this platform efficiently, the project engineering effort is divided into 4 teams totaling 11 members **(3 + 3 + 3 + 2)**. The workload is distributed equitably, ensuring every member owns a core component of the platform's lifecycle—from UI and APIs to Docker engine execution and Agentic standards.

### Team 1: Platform Core Engine (3 Members)
**Focus:** The underlying deployment mechanics, configuration parsing, and Docker runtime orchestration.
- **Member 1.1 (Runtime & Pod Manager):** Engineered the `Runtime Spec Generation` layer. Wrote the logic to dynamically generate custom Dockerfiles and `docker-compose` files based on the uploaded app. Implemented the "Pod" scaling model, managing sequential host port mapping and distributed container groupings.
- **Member 1.2 (App Inspector & Config Validator):** Developed the `App Inspection` module. Built the parsing logic for uploaded `config.yaml` files to automatically discover, classify, and validate the different artifact types (Agents vs. Tools vs. Services).
- **Member 1.3 (Command Execution & Lifecycle Operator):** Created the `Command Execution` layer. Implemented secure Python wrappers for all underlying Docker CLI operations (`docker save`, `docker load`, `docker compose build/up`) and managed the deployment lifecycle and error handling.

### Team 2: Platform API & Storage (3 Members)
**Focus:** The backend services, artifact persistence, and the operator-facing dashboard.
- **Member 2.1 (Artifact Repository Engineer):** Engineered the persistent `Artifact Repository`. Integrated MongoDB and GridFS to store, version, and retrieve the massive Docker image `tar` files and associated build metadata, allowing deployments from stored artifacts rather than source code.
- **Member 2.2 (Platform Backend Developer):** Built the core FastAPI backend and `State Store`. Developed the API routes (`/inspect`, `/build`, `/deploy`, `/status`) and the real-time event streaming logic to track active deployments and system operations.
- **Member 2.3 (Frontend Web Developer):** Designed and developed the `Platform Web UI`. Built an intuitive operator dashboard that visualizes pod topology, streams real-time Docker logs, and provides forms to map ports and trigger builds.

### Team 3: Agentic Framework Standards & Integration (3 Members)
**Focus:** Defining the generic architectural standards, abstractions, and communication buses that uploaded apps must follow to run on the platform.
- **Member 3.1 (Workflow & Orchestration Standards):** Designed the base abstractions for Orchestrators. Integrated LangGraph standards so any uploaded workflow engine can properly communicate its state machine transitions back to the platform.
- **Member 3.2 (Agent Services & LLM Integrator):** Developed the generic wrapper templates for Agent artifacts. Created the standard HTTP communication protocols (Agent-to-Agent routing) and implemented the interface layers for LLM model providers.
- **Member 3.3 (Tool Execution & Event Bus Developer):** Built the asynchronous Tool execution environment. Designed the Kafka-based event bus that allows the deployed Docker containers to communicate reliably and asynchronously (e.g., an Agent container pinging a Tool container).

### Team 4: Reference App & System DevOps (2 Members)
**Focus:** Validating the platform by implementing a reference application (InboxPilot) and managing end-to-end system environments.
- **Member 4.1 (Reference App Developer):** Built the "InboxPilot" demo application to prove the platform works. Developed the specific business logic for the Classify, Fetch, and Respond agents, the dummy tools, and the test payload generator.
- **Member 4.2 (DevOps & End-to-End Integration):** Owned system initialization and integration testing. Created the bootstrap scripts (`run.sh`, `build.sh`), managed the base `docker-compose.yml` for standing up the platform's MongoDB/Kafka dependencies, and ensured the generated App Docker networks communicate flawlessly with the host platform.
