# Platform Development & Implementation Plan

This document outlines the step-by-step roadmap for refactoring the platform into a multi-tenant, dynamically orchestrated PaaS model. Following these steps ensures incremental progress with continuous verification.

## 🏗 Core Development Methodology
* **One Feature at a Time:** Code, unit test locally.
* **Integrate & Test Again:** Merge with existing components and run integration tests.
* **Flow Tests:** Execute real system flows.
* **Verify via Observability:** Every step must be verified by checking the centralized observability layer, not just by looking at standard output.
* **Re-iterate:** Fix and refine before moving to the next task.

---

## Phase 1: Foundation & Observability Layer
*Before we distribute the system, we need to see what's happening everywhere.*

- [ ] **1.1 Build Centralized Telemetry Hub**
  - Implement a lightweight centralized logging/events service (can be a specific Kafka topic or MongoDB collection) that ingests logs from all platform components and running agents.
- [ ] **1.2 Standardize Logging Format**
  - Enforce structured JSON logging containing: `timestamp`, `component_type` (Master, Worker, App), `tenant_id`, `node_id`, `message`, `status`.
- [ ] **1.3 Simple Observability UI/CLI**
  - Create a quick read-only dashboard or CLI script (`platform_monitor.py`) to stream and filter logs by tenant, node, or service. 
  - *Testing Strategy:* Push dummy logs from multiple simulated sources and verify they cleanly appear in the monitor.

## Phase 2: Platform SDK Extraction & Refactoring
*Abstracting infrastructure away from the application developer.*

- [ ] **2.1 Extract `platform-sdk`**
  - Move the `a2a` Kafka integration out of the app folders and into a standalone library (`platform-sdk/`).
  - Create the LocalMockManager for the SDK to allow offline, non-Kafka testing.
  - *Testing Strategy:* Write unit tests in the SDK to verify message brokering works in both Kafka and Mock modes.
- [ ] **2.2 Create Base Classes**
  - Implement `BaseAgent`, `BaseService`, and `BaseTool` classes in the SDK.
  - Ensure these classes handle their own topic registration and message parsing behind the scenes.
- [ ] **2.3 Refactor App 1 & App 2**
  - Remove all `.sh` and `docker-compose` references.
  - Rewrite `config.yaml` to purely declare class paths (e.g., `class_path: inboxpilot.agents.classify_agent.ClassifyAgent`).
  - Consolidate agent construction: agents extend the SDK base classes directly (no separate factory module).
  - *Testing Strategy:* Run the refactored app locally using the SDK's local mock mode. Verify functionality via the observability logs.

## Phase 3: The Simulated Platform Compute Pool
*Replacing static Docker Compose generation with dynamic daemons.*

- [ ] **3.1 Create the Worker Daemon (`worker_node.py`)**
  - Represents the `VMLifecycle` and `AppLifecycle` processes running on a simulated compute node.
  - The process perpetually listens for "assignments" (payloads containing a `.zip` artefact, a config, and a `tenant_id`).
- [ ] **3.2 Implement Dynamic Class Loading**
  - Inside the Worker, implement Python `importlib` logic to unzip an artefact, read the declarative `config.yaml`, and dynamically instantiate the requested SDK instances.
  - *Testing Strategy:* Start a Worker Daemon locally. Manually send an assignment payload. Verify via Observability that the Worker downloads, loads, and starts the instances successfully.
- [ ] **3.3 Create the Master Node (`master_node.py`)**
  - Create the centralized brain that maintains a pool of available simulated Worker Nodes (e.g., starting 5 worker nodes locally in the background).
  - Handles API requests for deployments and assigns them to idle/active workers.
  - *Testing Strategy:* Submit a deployment request to the Master Node. Verify (via Observability) the Master Node instructing a specific Worker Node and the Worker acknowledging.

## Phase 4: Multi-Tenancy & Namespacing
*Running multiple customer instances safely on the same infrastructure.*

- [ ] **4.1 Implement Namespace Injection**
  - Update the Master Node so that when it assigns a deployment to a Worker, it provides a `TENANT_ID`.
  - Update the `platform-sdk` to automatically prefix all Kafka topics and consumer groups with `[TENANT_ID].` (e.g., `tenant_A.orchestrator.events`).
- [ ] **4.2 Data & State Isolation**
  - Update any persistent state connections (MongoDB/SQLite) in the SDK to use databases or collections namespaced by `TENANT_ID`.
  - *Testing Strategy (Flow Test):* Deploy the same App artefact twice with different Tenant IDs. Send a message to Tenant A's input queue. Verify via Observability that ONLY Tenant A's agents process it and Tenant B remains idle.

## Phase 5: End-to-End Orchestration & Scaling
*Bringing it all together.*

- [ ] **5.1 The App Deployment Flow**
  - Connect the Web UI to the new Master Node API.
  - Flow: User uploads `.zip` -> User defines Instance Count (`instances.yaml`) -> Master computes Pod placement (`pod.yaml`) -> Workers load and execute.
- [ ] **5.2 Dynamic Scaling Flow**
  - Add API endpoint to scale an existing Tenant's component (e.g., `ClassifyAgent: 1 -> 3`).
  - Master Node finds/provisions workers and sends new assignments alongside the existing ones.
  - *Testing Strategy (Flow Test):* Deploy an app. Monitor logs. Scale up a heavy component. Send 100 messages. Verify via Observability that multiple Worker Nodes pick up the messages via Kafka Consumer Group load balancing.

---

## 🛠 Testing & Verification Strategy Summary

1. **Unit Testing (Local):** Every module (Master Node, Worker Daemon, SDK) must have standalone tests to verify logic correctness (e.g., SDK namespaces strings correctly).
2. **Integration Testing:** Booting a Worker Daemon and having it successfully talk to Kafka and the Master Node API.
3. **Flow Testing:** Simulating a user uploading an app, deploying it, sending an initial business request, and scaling up.
4. **Observability Verification:** ALL flow tests must be validated by inspecting the Telemetry Hub. A test is only considered successful if the telemetry accurately reflects the intended behavior (e.g., routing, scaling, isolation).