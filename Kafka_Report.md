# Kafka Event-Driven Architecture Report (InboxPilot)

Repo link: https://github.com/Arman-03/inboxpilot-agentic-ai/tree/main

the branch is called feature/kafka-eda

> [!NOTE]
> This document details the architectural transition of the InboxPilot multi-agent framework from a synchronous HTTP pattern to a decoupled, resilient Kafka Event-Driven Architecture (EDA).

## 1. Architectural Transition & Sub-System Topologies

The prior multi-agent system relied strictly on HTTP/REST (FastAPI via `A2AClient`). In a distributed agentic workflow, HTTP inherently imposes blocking constraints and fragile cascade failures (e.g., if a tool worker is slow, the agent times out, which drops the orchestrator's connection).

By deploying Kafka (Redpanda) as the centralized message bus, and replacing `A2AClient` with an asynchronous `KafkaRPC` abstraction, we decouple task generation from task execution. 

### Implementation Architecture (Mermaid)

```mermaid
flowchart TD
    %% Define Nodes
    Orchestrator("Orchestrator (FastAPI)")
    KafkaBus[("Kafka Message Broker\n(redpanda/kafka)")]
    
    %% Topics
    subgraph Topics [Kafka Topics Layer]
        Cmds[agent.commands]
        Reps[agent.responses]
        TReq[tool.requests]
        TRes[tool.results]
    end

    %% Agents
    subgraph Agents [Agent Workers]
        AC["Classify Agent"]
        AF["Fetch Agent"]
        AR["Respond Agent"]
    end

    %% Tools
    subgraph Tools [Tool Workers]
        IMAP["IMAP Tool"]
        CAL["Calendar Tool"]
        DRAFT["Draft Tool"]
    end

    %% Wiring: Orchestrator -> Agents
    Orchestrator -->|1. Dispatch Agent Task| Cmds
    Reps -->|6. Resolve Workflow| Orchestrator
    
    %% Wiring: Agents
    Cmds -.->|Consume (Filter target)| AC
    AC -->|2. Return Results| Reps
    
    Cmds -.->|Consume (Filter target)| AR
    AF -->|Return Results| Reps
    
    %% Wiring: Agents -> Tools
    AR -->|3. Request Sub-Task| TReq
    TRes -.->|5. Await Result| AR
    AR -->|Return Results| Reps

    %% Wiring: Tools
    TReq -.->|4. Consume & Execute| IMAP
    IMAP -->|Publish Output| TRes
    
    %% Wiring Style Notes
    style KafkaBus fill:#f97316,stroke:#c2410c,stroke-width:2px,color:#fff
```

## 2. Implementation Specifications

The framework utilizes several technical patterns to achieve zero-HTTP agent-to-agent capabilities:

1. **`KafkaRPC` Client Engine**: 
   - Uses `aiokafka` coupled with `asyncio.Future` dictionaries. 
   - A caller generates a unique `trace_id` and publishes a message to `target_topic` while yielding the event loop.
   - A dedicated `_response_loop` consumer constantly listens to `response_topic`. When the `trace_id` matches an open future, it injects the execution result to resume the caller.

2. **Fault-Tolerant Initialization**:
   - Background processors lack HTTP healthcheck recovery natively.
   - `KafkaRPC.start()` and `KafkaRPC.listen()` utilize robust exponent-like retry loops. As verified during our build tests, agents waiting for Kafka to initialize can safely block for up to 60 seconds across 30 connection attempts until the Broker assumes partition leadership, completely preventing fatal container panics.

3. **Event Subscriptions by Group**:
   - Each microservice launches via `asyncio.create_task()`.
   - Tool execution binds via explicit Kafka logic like `consumer = AIOKafkaConsumer(group_id="tool_group_calendar", auto_offset_reset="earliest")`.
