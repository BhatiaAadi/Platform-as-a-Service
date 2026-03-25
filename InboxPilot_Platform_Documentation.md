---
title: "InboxPilot -- Agentic AI Email Assistant"
subtitle: "Complete Platform Architecture and Documentation"
author: "Drishti IAS"
date: 2026-03-25
lang: en
toc: true
toc-depth: 4
numbersections: true
geometry: margin=2.5cm
fontsize: 11pt
documentclass: report
header-includes:
  - \usepackage{booktabs}
  - \usepackage{longtable}
  - \usepackage{listings}
  - \lstset{breaklines=true, basicstyle=\ttfamily\small}
---

\newpage

# Executive Summary

InboxPilot is an **agentic AI email assistant** that autonomously fetches, classifies, and
drafts replies to emails. It is built on **LangGraph** for orchestration and **Groq** (Llama 3)
for LLM inference. The system operates in two architectural modes:

1. **Monolith Mode** -- a single-process CLI application where all agents run in-process.
2. **Distributed A2A Mode** -- a microservices architecture where each agent is an
   independent FastAPI service communicating via Google's
   [Agent2Agent (A2A) protocol](https://developers.google.com/agent2agent) over HTTP
   (JSON-RPC 2.0), orchestrated by a PaaS-style supervisor with Apache Kafka as the
   message bus.

The platform **never sends email automatically**. All drafted replies require explicit
human approval. The system supports both a **demo mode** (with hardcoded sample emails)
and a **production mode** (connecting to a real Gmail IMAP inbox).

\newpage

# System Architecture

## High-Level Architecture Diagram

```
                    ┌─────────────────────────────────────────┐
                    │           USER INTERFACE                │
                    │                                         │
                    │  inboxpilot CLI   inboxpilot-dist CLI   │
                    │  (Click + Rich)   (Click + Rich)        │
                    └────────┬──────────────────┬─────────────┘
                             │                  │
              ┌──────────────┘                  └──────────────┐
              ▼                                                ▼
   ┌─────────────────────┐                  ┌────────────────────────────┐
   │   MONOLITH MODE     │                  │   DISTRIBUTED A2A MODE     │
   │                     │                  │                            │
   │  LangGraph          │                  │  Supervisor        :8080   │
   │  StateGraph          │                 │  (LangGraph + FastAPI)     │
   │  (in-process)       │                  │         │                  │
   │                     │                  │   POST /a2a (JSON-RPC)     │
   │  fetch_agent        │                  │   ┌─────┼──────┐          │
   │  classify_agent     │                  │   ▼     ▼      ▼          │
   │  respond_agent      │                  │ fetch classify respond    │
   │                     │                  │ :8001  :8002    :8003      │
   └─────────────────────┘                  └────────────────────────────┘
              │                                        │
              ▼                                        ▼
   ┌─────────────────────┐                  ┌────────────────────────────┐
   │    EXTERNAL DEPS     │                 │     PaaS INFRASTRUCTURE    │
   │                     │                  │                            │
   │  Gmail IMAP         │                  │  Kafka + Zookeeper         │
   │  Groq API (Llama 3) │                  │  repo-server (topology)    │
   │  Local JSON DB      │                  │  Docker Compose            │
   └─────────────────────┘                  └────────────────────────────┘
```

## Deployment Modes

### Monolith Mode

In monolith mode, the entire pipeline runs as a single Python process. The user
interacts via the `inboxpilot` CLI, which invokes the LangGraph `StateGraph` directly.
All three agents (fetch, classify, respond) execute in-process as regular Python
function calls. State is held in a `TypedDict` dictionary and persisted to a local
JSON file.

### Distributed A2A Mode

In distributed mode, each agent runs as an independent FastAPI microservice. The
supervisor holds the LangGraph graph and, instead of calling Python functions, each
node makes an async HTTP request to the corresponding agent service using the A2A
protocol. The services communicate via JSON-RPC 2.0 over HTTP.

### PaaS Mode (Docker Compose)

The Docker Compose stack represents a **Platform-as-a-Service** architecture with:

- A **repository server** (`repo-server`) that serves topology configuration.
- A **Kafka broker** (with Zookeeper) for asynchronous inter-agent messaging.
- A **supervisor** (master node) that pulls topology from the repo-server and
  broadcasts it over Kafka.
- **Agent-node runtimes** that subscribe to Kafka topics and process tasks.

\newpage

# The A2A Protocol

## What is A2A?

Google's Agent2Agent (A2A) protocol is an open standard for AI agent-to-agent
communication. It defines:

- **Agent Cards** -- JSON metadata served at `GET /.well-known/agent.json` describing
  each agent's name, capabilities, input/output schemas, and URL.
- **Tasks** -- Structured work units sent via `POST /a2a` as JSON-RPC 2.0 requests.
  Each task has a `method`, `params`, `status` (`submitted` → `running` → `completed` /
  `failed`), and `artifacts` (results).
- **Transport** -- Plain HTTP + JSON. No proprietary SDKs required.

## A2A Implementation in InboxPilot

### Wire Format Models (`a2a/models.py`)

The A2A wire format is implemented with Pydantic v2 models:

| Model              | Purpose                                                    |
|--------------------|------------------------------------------------------------|
| `AgentCard`        | Agent discovery metadata (name, description, capabilities) |
| `AgentCapability`  | A single capability with input/output JSON schemas         |
| `TaskInput`        | Method name + parameters for a task                        |
| `TaskResult`       | List of artifact dicts + metadata                           |
| `Task`             | Full task object with ID, status, input, result, error     |
| `A2ARequest`       | JSON-RPC 2.0 envelope (jsonrpc, method, params, id)        |
| `A2AResponse`      | JSON-RPC 2.0 response (result or error)                    |
| `A2AError`         | Error object with code + message                            |

### Base Server (`a2a/server.py`)

`A2AServer` is an abstract base class that provides the FastAPI router with three
endpoints:

1. **`GET /.well-known/agent.json`** -- Returns the agent's `AgentCard`.
2. **`GET /health`** -- Liveness probe returning `{"status": "ok"}`.
3. **`POST /a2a`** -- JSON-RPC dispatcher. Only accepts `method: "tasks/send"`.
   Delegates to the abstract `handle_task()` method.

Each service subclasses `A2AServer`, sets its `agent_card`, and implements
`handle_task(task_input: TaskInput) -> list[dict]`.

### Async Client (`a2a/client.py`)

`A2AClient` is an async context manager wrapping `httpx.AsyncClient` with:

- Automatic construction of JSON-RPC 2.0 `A2ARequest` envelopes.
- **3x retry** with exponential backoff (1s, 2s, 4s) on transient HTTP errors.
- Validation of response into `A2AResponse` → `Task` → `TaskResult`.
- Raising `RuntimeError` on `status: "failed"` or missing results.

### Kafka Message Bus (`a2a/kafka_bus.py`)

`PlatformBus` is a synchronous Kafka wrapper for PaaS-mode communication:

- Uses `kafka-python`'s `KafkaProducer` with JSON serialization.
- Retries Kafka broker connection up to 15 times with 3-second intervals.
- Provides `async send(topic, message)` and `async stop_producer()`.
- Exposed as a module-level singleton `bus` for simple imports.

## A2A Request / Response Example

**Request (supervisor → classify-service):**

```json
POST http://classify-service:8002/a2a

{
  "jsonrpc": "2.0",
  "method": "tasks/send",
  "params": {
    "input": {
      "method": "email_classify",
      "params": {
        "email": {
          "id": "demo_001",
          "subject": "Q4 Budget Review",
          "body_text": "Hi, need your input by Friday...",
          "sender": {"name": "Sarah", "email": "sarah@company.com"}
        }
      }
    }
  },
  "id": "req_a1b2c3"
}
```

**Response (classify-service → supervisor):**

```json
{
  "jsonrpc": "2.0",
  "result": {
    "id": "task_x9y8z7",
    "status": "completed",
    "result": {
      "artifacts": [{
        "category": "urgent-action",
        "confidence": 0.90,
        "priority": 8,
        "reasoning": "Mentions Friday EOD deadline."
      }]
    }
  }
}
```

\newpage

# Core Package (`core/`)

The `core/` directory (installed as the `inboxpilot` Python package) contains all
business logic for the monolith mode. It is also imported by the distributed service
microservices.

## Data Models (`core/models.py`)

All data structures are Pydantic v2 `BaseModel` subclasses:

### `EmailObject`

| Field         | Type                  | Description                              |
|---------------|-----------------------|------------------------------------------|
| `id`          | `str`                 | Auto-generated (`msg_<hex8>`)            |
| `subject`     | `str`                 | Email subject line                       |
| `sender`      | `SenderInfo`          | Sender name + email                      |
| `recipients`  | `List[str]`           | Recipient email addresses                |
| `date`        | `str`                 | ISO timestamp string                      |
| `body_text`   | `str`                 | Plain text body                          |
| `body_html`   | `Optional[str]`       | HTML body (optional)                     |
| `attachments` | `List[AttachmentMeta]`| Attachment metadata                      |
| `thread_id`   | `Optional[str]`       | Thread identifier                        |
| `flags`       | `List[str]`           | Email flags (e.g., `["unread"]`)         |

### `ClassificationResult`

| Field                  | Type         | Description                            |
|------------------------|--------------|----------------------------------------|
| `email_id`             | `str`        | ID of the classified email             |
| `category`             | `str`        | One of the six categories (see below)  |
| `confidence`           | `float`      | 0.0--1.0 confidence score              |
| `priority`             | `int`        | 1--10 priority score                   |
| `reasoning`            | `str`        | One-sentence explanation               |
| `suggested_action`     | `str`        | Recommended action                     |
| `required_tools`       | `List[str]`  | Tools needed (e.g., `calendar_check`)  |
| `estimated_handle_time`| `str`        | Estimated handling time                |

### `DraftObject`

| Field               | Type            | Description                          |
|---------------------|-----------------|--------------------------------------|
| `draft_id`          | `str`           | Auto-generated (`draft_<hex8>`)      |
| `email_id`          | `str`           | ID of the original email             |
| `subject`           | `str`           | Reply subject (starts with `Re:`)    |
| `body`              | `str`           | Full draft body                      |
| `tone`              | `str`           | `professional-friendly` / `formal` / `casual` |
| `word_count`        | `int`           | Auto-computed from body              |
| `proposed_meetings` | `List[TimeSlot]`| Calendar slots for meeting requests  |
| `confidence`        | `float`         | LLM confidence score                 |
| `requires_approval` | `bool`          | Always `True` (safety guard)         |
| `created_at`        | `str`           | ISO timestamp                        |

### Supporting Models

- **`SenderInfo`**: `name: str` + `email: str`
- **`AttachmentMeta`**: `filename`, `size` (bytes), `content_type`
- **`TimeSlot`**: `day`, `time`, `duration_minutes`
- **`ActionLog`**: `email_id`, `action`, `timestamp`, `details`
- **`ErrorLog`**: `email_id`, `error`, `timestamp`, `agent`

## Pipeline State (`core/state.py`)

The LangGraph state is defined as a `TypedDict` named `InboxState`:

```python
class InboxState(TypedDict):
    session_id: str
    started_at: str
    emails: List[Dict[str, Any]]
    current_email_idx: int
    total_emails: int
    classifications: Dict[str, Dict[str, Any]]
    actions_taken: List[Dict[str, Any]]
    drafts_created: List[Dict[str, Any]]
    errors: List[Dict[str, Any]]
    retry_count: Dict[str, int]
    next_step: str    # "fetch" | "classify" | "respond" | "done"
    status: str       # "running" | "completed" | "error"
```

The state dictionary is the **single source of truth** throughout a pipeline run.
It accumulates results as each node processes data and passes control forward.

## Orchestrator (`core/orchestrator.py`)

The orchestrator builds and runs the LangGraph `StateGraph`. It defines four nodes
and three conditional edge routers.

### State Machine Topology

```
                        START
                          │
                   ┌──────▼──────┐
                   │  fetch_node │
                   └──────┬──────┘
                 emails?  │  no emails
                 ┌────────┘       └──── END
                 ▼
          ┌──────────────┐
     ┌─── │ classify_node│
     │    └──────┬───────┘
     │           │
     │    ┌──────▼──────────────────┐
     │    │  category?              │
     │    │  urgent/meeting → RESPOND│
     │    │  newsletter/spam → SKIP │
     │    │  personal → FLAG        │
     │    └──────┬──────────────────┘
     │           │ needs reply
     │    ┌──────▼──────┐
     │    │ respond_node│
     │    └──────┬──────┘
     │           │
     │    ┌──────▼──────┐
     └─── │ advance_node│
          └──────┬──────┘
                 │ more?    done?
                 └── classify ──── END
```

### Node Implementations

1. **`fetch_node`** -- Calls `run_fetch_agent()` with the config. Populates
   `state["emails"]`, sets `total_emails` and `current_email_idx`. Routes to
   `classify` if emails found, else `done`.

2. **`classify_node`** -- Processes `state["emails"][current_email_idx]`. Calls
   `run_classify_agent()` with the current email. Stores the `ClassificationResult`
   in `state["classifications"]`. Decides `next_step` based on category:
   - `newsletter` / `spam` / `notification` → archive, skip to next email
   - `personal` → flag for manual review, skip to next email
   - `urgent-action` / `meeting-request` → go to respond

3. **`respond_node`** -- Calls `run_respond_agent()` with both the email and its
   classification. Appends the `DraftObject` to `state["drafts_created"]`. Persists
   draft to the database. Always routes to `advance` afterwards.

4. **`advance_node`** -- Increments `current_email_idx`. If more emails remain,
   routes back to `classify`; otherwise routes to `done`.

### Router Functions

| Function                | Inspects         | Routes To                    |
|-------------------------|------------------|------------------------------|
| `route_after_fetch`     | `next_step`      | `classify` or `END`          |
| `route_after_classify`  | `next_step`      | `respond`, `advance`, or `END`|
| `route_after_advance`   | `next_step`      | `classify` or `END`          |

### Public API

```python
def run_pipeline(config: dict, db: SimulatedDatabase, logger=print) -> InboxState
```

Creates a new session, initializes the state, builds the graph, invokes it, and
returns the final `InboxState`.

\newpage

# Agents

## Fetch Agent (`core/agents/fetch_agent.py`)

The fetch agent retrieves emails based on the configured mode.

- **Demo mode**: Returns up to `email_count` (default 5) hardcoded realistic sample
  emails with a simulated latency delay.
- **Production mode**: Connects to a real Gmail IMAP server using SSL, fetches up to
  `max_fetch` unseen emails from the configured folder, parses RFC822 messages, and
  constructs `EmailObject` instances.

### Demo Emails

The five demo emails cover distinct classification categories:

| Subject                                        | Expected Category  |
|------------------------------------------------|--------------------|
| "Q4 Budget Review -- Need your input by Friday"| `urgent-action`    |
| "Sync on API integration timeline"             | `meeting-request`  |
| "Python Weekly -- Issue 512"                   | `newsletter`       |
| "Build #4521 passed ✓"                         | `notification`     |
| "Lunch tomorrow?"                              | `personal`         |

## Classify Agent (`core/agents/classify_agent.py`)

The classify agent uses **Groq's Llama 3.3 70b** (`llama-3.3-70b-versatile`) to
categorize a single email.

### System Prompt

The agent is instructed to analyse the email and respond **only** with a JSON object
matching a strict schema. No markdown fences or extra text allowed.

### Classification Categories

| Category          | Definition                                          |
|-------------------|-----------------------------------------------------|
| `urgent-action`   | Requires response within 24h, mentions deadline     |
| `meeting-request` | Scheduling intent, mentions meeting/availability    |
| `newsletter`      | Bulk content, has unsubscribe link                  |
| `notification`    | Automated alert, no-reply sender, CI notifications  |
| `spam`            | Unsolicited commercial or phishing content          |
| `personal`        | Non-work, from personal contacts                    |

### LLM Configuration

- **Model**: `llama-3.3-70b-versatile` (configurable)
- **Temperature**: `0.1` (low for consistent classification)
- **Input**: Subject, sender, date, attachments, body (truncated to 800 chars)

### Output Processing

The raw LLM response is stripped of any accidental markdown code fences and parsed
as JSON. The result is mapped to a `ClassificationResult` Pydantic model.

## Respond Agent (`core/agents/respond_agent.py`)

The respond agent uses **Groq's Llama 3.1 8b** (`llama-3.1-8b-instant`) to generate
a professional draft reply.

### Context Assembly

The agent assembles a rich prompt with:

1. The original email (sender, subject, body)
2. The classification result (category, priority, suggested action)
3. Available calendar slots (if meeting-related)
4. User writing style samples from the style tool

### Tone Adaptation

| Category          | Tone Context |
|-------------------|--------------|
| `personal`        | `casual`     |
| `urgent-action`   | `urgent`     |
| Everything else   | `formal`     |

### Output Processing

The agent includes robust JSON parsing with three fallback strategies:

1. Direct `json.loads()`
2. Sanitized JSON (fix literal newlines inside string values)
3. Regex-based field-by-field extraction as last resort

### LLM Configuration

- **Model**: `llama-3.1-8b-instant` (configurable)
- **Temperature**: `0.7` (higher for varied writing)

\newpage

# Tools

## IMAP Tool (`core/tools/imap_tool.py`)

### `fetch_emails_demo(latency_ms, count)`

Returns `count` hardcoded `EmailObject` instances with a simulated latency delay.
Each demo email has realistic content, sender info, dates, and flags.

### `fetch_emails_real(host, port, username, password, folder, max_fetch)`

Connects to a real IMAP server via SSL (`imaplib.IMAP4_SSL`), fetches the last
`max_fetch` unseen messages, parses RFC822 format, extracts plain text body, sender
info, subject, date, and constructs `EmailObject` instances.

## Calendar Tool (`core/tools/calendar_tool.py`)

### `get_free_slots_demo(latency_ms)`

Returns three hardcoded `TimeSlot` objects:

- Thursday 2:00pm (30 min)
- Friday 10:00am (30 min)
- Monday 3:00pm (30 min)

### `format_slots(slots)`

Formats slots into a human-readable string for email drafts. Example:
`"Thursday at 2:00pm (30 min), Friday at 10:00am (30 min), or Monday at 3:00pm (30 min)"`

## Draft Tool (`core/tools/draft_tool.py`)

### `save_draft_demo(draft)`

Saves a `DraftObject` to the `demo_drafts/` directory as a plain text file. The file
includes the draft ID, email ID, subject, creation timestamp, confidence score, body
text, and any proposed meeting slots.

## Search Tool (`core/tools/search_tool.py`)

### `web_search_demo(query, num_results, latency_ms)`

Returns mock search results from a hardcoded database. Used to look up sender
information. Contains mock entries for:

- Sarah Chen (VP Finance at Acme Corp)
- Mike Johnson (Solutions Architect at PartnerCo)
- Python Weekly newsletter

## Style Tool (`core/tools/style_tool.py`)

### `get_style_samples(context, limit)`

Returns user writing style samples for a given context (`formal`, `casual`, `urgent`).
The agent uses these to match the user's writing style when drafting replies.

### `get_style_summary()`

Returns a summary dict with average length, common sign-offs, formality level, and
typical response time.

### Built-in Style Samples

Five samples are included covering:

- **Formal** (2 samples): Professional, acknowledges receipt, promises follow-up
- **Casual** (2 samples): Friendly, uses exclamation marks, informal closings
- **Urgent** (1 sample): Time-sensitive acknowledgment, promises quick turnaround

\newpage

# CLI Interface

## Monolith CLI (`inboxpilot`)

Registered as the `inboxpilot` console script via `pyproject.toml`. Built with
**Click** for argument parsing and **Rich** for terminal formatting.

### Commands

#### `inboxpilot check`

Runs the full AI pipeline:

1. Validates `GROQ_API_KEY` is set
2. Loads `config.yaml`
3. Initializes the `SimulatedDatabase`
4. Sets up a Rich-formatted logger with color-coded output
   - Blue: `[FETCH]` messages
   - Green: `[CLASSIFY]` messages
   - Magenta: `[RESPOND]` messages
   - Dim: Arrow (`→`) detail lines
5. Calls `run_pipeline()` and prints a summary table

#### `inboxpilot review`

Interactively reviews pending draft responses:

- Lists all unapproved drafts from the database
- For each draft, displays: recipient, proposed meeting slots, draft body
- Offers four actions:
  - `[a]pprove` -- marks draft as approved
  - `[e]dit` -- opens inline editor (paste new body)
  - `[d]iscard` -- deletes the draft
  - `[s]kip` -- moves to next draft

#### `inboxpilot config`

Interactive configuration wizard that sets:

- Mode (`demo` / `production`)
- API key (session-only)
- Demo email count
- Auto-save drafts toggle

#### `inboxpilot learn`

Simulates learning the user's writing style by seeding style samples into the
database from the built-in `STYLE_SAMPLES` list.

#### `inboxpilot stats`

Displays processing statistics:

- Sessions run, emails processed, drafts created/approved
- Average classification confidence
- Category breakdown table
- Estimated time saved (3 min per approved draft)
- Recent sessions list

## Distributed CLI (`inboxpilot-dist`)

Registered as the `inboxpilot-dist` console script. Communicates with the supervisor
service via HTTP.

### `inboxpilot-dist check`

1. Checks supervisor health at `GET /health`
2. Sends `POST /pipeline/run` with `{"mode": "demo"|"production"}`
3. Waits for completion (up to 300s timeout)
4. Prints color-coded log lines from the response
5. Displays session summary table

**Options:**
- `--mode` (`demo` / `production`, default: `production`)
- `--supervisor-url` (default: `$SUPERVISOR_URL` or `http://localhost:8080`)

\newpage

# Database Layer (`core/db.py`)

## `SimulatedDatabase`

An in-memory database with optional JSON file persistence. Stores four entity types
using Python dataclasses:

### Data Records

| Record          | Fields                                                              |
|-----------------|---------------------------------------------------------------------|
| `SessionRecord` | `id`, `started_at`, `ended_at`, `emails_processed`, `drafts_created`, `status` |
| `EmailRecord`   | `id`, `session_id`, `subject`, `sender_email`, `received_at`, `classification`, `confidence`, `action_taken`, `draft_id` |
| `DraftRecord`   | `id`, `email_id`, `subject`, `body`, `created_at`, `approved`, `sent_at`, `proposed_meetings` |
| `StyleSample`   | `text`, `context`, `created_at`                                     |

### Operations

| Category   | Methods                                                        |
|------------|----------------------------------------------------------------|
| Sessions   | `create_session`, `update_session`, `get_session`, `list_sessions` |
| Emails     | `save_email`, `get_email`, `get_emails_by_session`             |
| Drafts     | `save_draft`, `get_pending_drafts`, `approve_draft`, `discard_draft`, `get_draft` |
| Style      | `add_style_sample`, `get_style_samples`                        |
| Stats      | `get_stats()` -- aggregate statistics across all entities      |
| Persistence| `save()` -- serialize to JSON; `_load()` -- deserialize from JSON |

### Persistence

The database saves to `inboxpilot_memory.json` (configurable via
`memory.persist_path` in `config.yaml`). Auto-save is controlled by `memory.auto_save`.
Data survives across sessions. Corrupt files are silently ignored (fresh start).

\newpage

# Configuration (`config.yaml`)

The configuration file has seven top-level sections:

## `app`

```yaml
app:
  name: "InboxPilot"
  version: "1.0.0"
  mode: "demo"           # "demo" | "production"
  demo:
    email_count: 5
    simulate_latency: true
    latency_ms: 300
```

## `email`

```yaml
email:
  imap_host: "imap.gmail.com"
  imap_port: 993
  username: "${INBOX_EMAIL}"
  password: "${INBOX_PASSWORD}"
  check_folder: "INBOX"
  max_fetch: 10
  mark_as_read: false
  drafts_folder: "Drafts"
  auto_save_drafts: true
```

## `calendar`

```yaml
calendar:
  provider: "none"          # none | google | outlook
  meeting_duration_minutes: 30
  buffer_minutes: 15
  max_days_ahead: 5
  preferred_hours: "9:00-17:00"
```

## `agents`

```yaml
agents:
  fetch:
    retry_attempts: 3
    retry_delay_seconds: 2
    timeout_seconds: 30
  classify:
    model: "llama-3.3-70b-versatile"
    temperature: 0.1
    confidence_threshold: 0.8
    auto_archive_categories: ["newsletter", "spam"]
  respond:
    model: "llama-3.1-8b-instant"
    temperature: 0.7
    max_tokens: 500
    require_approval: true
```

## `memory`

```yaml
memory:
  type: "simulated"
  persist_path: "inboxpilot_memory.json"
  auto_save: true
  retain_history_days: 30
```

## `logging`

```yaml
logging:
  level: "INFO"
  show_agent_thoughts: true
  show_tool_calls: true
  log_file: "inboxpilot.log"
  trace_file: "agent_traces.jsonl"
```

## `security`

```yaml
security:
  allowed_domains: []
  blocked_domains: ["suspicious.com", "phishing.net"]
  max_attachment_size_mb: 10
  sanitize_html: true
```

## Config Loader (`core/config_loader.py`)

The config loader:

1. Loads `config.yaml` using `pyyaml`
2. Loads `.env` file using `python-dotenv`
3. Overrides email username/password with `INBOX_EMAIL` and `INBOX_PASSWORD`
   environment variables
4. Returns a merged dict

\newpage

# Distributed Services (`services/`)

## Service Architecture

Each distributed service follows the same pattern:

1. Subclass `A2AServer` from `a2a/server.py`
2. Define an `AgentCard` with capabilities and JSON schemas
3. Implement `handle_task(task_input)` → call the corresponding agent function
4. Create a FastAPI `app` and include the service's router
5. Run with Uvicorn on a designated port

## Fetch Service (`services/fetch-service/`)

- **Port**: 8001
- **A2A Method**: `email_fetch`
- **Input**: `{"mode": "demo"|"production"}`
- **Output**: List of `EmailObject` dicts
- **Implementation**: Calls `run_fetch_agent()` from `core/agents/fetch_agent.py`

## Classify Service (`services/classify-service/`)

- **Port**: 8002
- **A2A Method**: `email_classify`
- **Input**: `{"email": <EmailObject dict>}`
- **Output**: `[ClassificationResult dict]`
- **Implementation**: Calls `run_classify_agent()` from `core/agents/classify_agent.py`

## Respond Service (`services/respond-service/`)

- **Port**: 8003
- **A2A Method**: `email_respond`
- **Input**: `{"email": <EmailObject dict>, "classification": <ClassificationResult dict>}`
- **Output**: `[DraftObject dict]`
- **Implementation**: Calls `run_respond_agent()` from `core/agents/respond_agent.py`

## Supervisor (`services/supervisor/`)

The supervisor consists of three components:

### LangGraph Graph (`graph.py`)

A distributed variant of the monolith orchestrator. The `PipelineState` TypedDict
is similar to `InboxState` but includes a `log` field for timestamped messages
and a `mode` field.

Each node is an **async function** that creates an `A2AClient`, sends a task to the
remote service, and processes the response. The graph topology is identical to the
monolith: `fetch → classify → [respond] → advance → [classify | END]`.

Service URLs are read from environment variables at call time (not import time):

- `FETCH_SERVICE_URL` (default: `http://fetch-service:8001`)
- `CLASSIFY_SERVICE_URL` (default: `http://classify-service:8002`)
- `RESPOND_SERVICE_URL` (default: `http://respond-service:8003`)

### FastAPI Server (`main.py`)

The supervisor's `main.py` serves as the **PaaS Master Node**:

- Connects to Kafka on startup (in a background task to avoid blocking Uvicorn)
- Pulls topology configuration from the `repo-server` via
  `GET /config/inboxpilot`
- Broadcasts the topology over Kafka topic `master-events`
- Exposes:
  - `GET /health` -- returns `{"status": "ok", "role": "supervisor"}`
  - `POST /execute` -- translates HTTP POST into a Kafka event on `master-events`

### Distributed CLI (`cli.py`)

The `inboxpilot-dist` CLI (described in section 7) that interfaces with the
supervisor REST API.

## Agent Node Runtime (`services/agent-node/`)

A generic runtime container for PaaS-mode deployment:

- Reads `NODE_ROLE` environment variable (`orchestrator`, `classify`, `fetch`)
- Connects to Kafka on startup in a background thread
- Subscribes to `master-events` Kafka topic in a persistent consumer loop
- Logs received messages for debugging
- Exposes `GET /health` and `POST /execute` (forwards to Kafka `orchestrator-events`)

## Repository Server (`repo-server/`)

A minimal FastAPI configuration server for the PaaS architecture:

- Serves topology configuration at `GET /config/{app_name}`
- Returns a hardcoded config for `inboxpilot`:
  ```json
  {
    "agents": 6,
    "models": 4,
    "tools": 10,
    "topology": ["classify", "fetch", "respond"]
  }
  ```
- Health check at `GET /health`

\newpage

# Email Processing Pipeline

## Pipeline Flow

```
User runs "inboxpilot check" or "inboxpilot-dist check"
         │
         ▼
    ┌─────────┐
    │  FETCH   │  Connect to IMAP / generate demo emails
    └────┬────┘
         │ emails[]
         ▼
    ┌──────────┐
    │ CLASSIFY  │◄────────────────────┐
    └────┬─────┘                      │
         │ ClassificationResult       │
         ▼                            │
    ┌──────────────────────┐          │
    │ Category Routing      │         │
    │                       │         │
    │ urgent-action ──► RESPOND ──┐   │
    │ meeting-request ─► RESPOND ─┤   │
    │ newsletter ─────► ARCHIVE   │   │
    │ notification ───► ARCHIVE   │   │
    │ personal ───────► FLAG      │   │
    │ spam ───────────► ARCHIVE   │   │
    └───────────────────┬─────────┘   │
                        │             │
                   ┌────▼────┐        │
                   │ ADVANCE  │───────┘
                   └────┬────┘  (if more emails)
                        │
                        ▼ (no more emails)
                      DONE
```

## Category Routing Rules

| Category          | Action         | Draft Created? | Human Approval Needed? |
|-------------------|----------------|----------------|------------------------|
| `urgent-action`   | Generate draft | Yes            | Yes (always)           |
| `meeting-request` | Generate draft | Yes            | Yes (always)           |
| `newsletter`      | Archive        | No             | No                     |
| `notification`    | Archive        | No             | No                     |
| `personal`        | Flag for review| No             | Yes (manual decision)  |
| `spam`            | Archive        | No             | No                     |

## Safety Guarantees

1. **No email is ever sent automatically** -- all drafts require explicit approval
   via `inboxpilot review`.
2. **`mark_as_read`** defaults to `false` -- emails stay unread in the inbox.
3. **No data leaves the machine** except LLM API calls to Groq's servers.
4. **Drafts are saved locally** to `demo_drafts/` and the JSON database.

\newpage

# Containerization and Deployment

## Docker Base Image (`Dockerfile.base`)

All services share a common base image:

- **Base**: `python:3.12-slim`
- **System dependencies**: `gcc` (for compilation of native extensions)
- **Project**: Copies the full repo to `/app`
- **Install**: `pip install -e ".[distributed]"` (includes FastAPI, Uvicorn, httpx)

## Docker Compose (`docker-compose.yml`)

The PaaS architecture defines six services:

| Service            | Image/Build             | Port(s)      | Depends On         |
|--------------------|--------------------------|--------------|---------------------|
| `repo`             | `repo-server/Dockerfile` | `8080:8000`  | None                |
| `zookeeper`        | `confluentinc/cp-zookeeper:7.3.2` | `2181` | None          |
| `kafka`            | `confluentinc/cp-kafka:7.3.2` | `29092`   | `zookeeper`         |
| `supervisor`       | `services/supervisor/Dockerfile` | `5001:5000` | `kafka`        |
| `runtime-orch-1`   | `services/agent-node/Dockerfile` | --       | `supervisor`        |
| `runtime-agent-1`  | `services/agent-node/Dockerfile` | --       | `supervisor`        |
| `runtime-agent-2`  | `services/agent-node/Dockerfile` | --       | `supervisor`        |

All services are connected via a `platform` bridge network.

### Environment Variables

| Variable                    | Service       | Purpose                          |
|-----------------------------|---------------|----------------------------------|
| `ROLE=Master`               | supervisor    | Identifies the master node       |
| `REPO_URL=http://repo:8000` | supervisor    | URL of the repository server     |
| `KAFKA_BOOTSTRAP_SERVERS`   | all           | Kafka broker address             |
| `NODE_ROLE`                 | agent-nodes   | Agent role (`orchestrator`, `classify`, `fetch`) |

## Running the Platform

### Quick Start (Monolith -- Demo Mode)

```bash
git clone <repo-url> && cd InboxPilot-Agentic-App
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
export GROQ_API_KEY="gsk_..."
inboxpilot check
```

### Production Mode (Real Email)

1. Set `config.yaml`: `app.mode: "production"`
2. Get a Gmail App Password (requires 2-Step Verification)
3. Create `.env`:
   ```
   INBOX_EMAIL="you@gmail.com"
   INBOX_PASSWORD="abcdefghijklmnop"
   GROQ_API_KEY="gsk_..."
   ```
4. Run:
   ```bash
   inboxpilot check
   inboxpilot review   # approve drafts
   ```

### Distributed Mode (No Docker)

```bash
pip install -e ".[distributed]"

# Terminal 1
PYTHONPATH=$ROOT python services/fetch-service/main.py

# Terminal 2
PYTHONPATH=$ROOT python services/classify-service/main.py

# Terminal 3
PYTHONPATH=$ROOT python services/respond-service/main.py

# Terminal 4
PYTHONPATH=$ROOT \
  FETCH_SERVICE_URL=http://localhost:8001 \
  CLASSIFY_SERVICE_URL=http://localhost:8002 \
  RESPOND_SERVICE_URL=http://localhost:8003 \
  python services/supervisor/main.py

# Run pipeline
SUPERVISOR_URL=http://localhost:8080 inboxpilot-dist check --mode demo
```

### Docker Compose (PaaS Mode)

```bash
docker compose up --build         # Start all services
inboxpilot-dist check --mode demo # Run pipeline
docker compose down               # Stop
```

### Helper Script

```bash
python scripts/run_all_services.py   # Starts all 4 services locally
```

This script auto-detects the Python interpreter (venv or pipx), sets up the
correct `PYTHONPATH` and service URLs, and manages all subprocesses with graceful
shutdown on `Ctrl+C`.

\newpage

# Project Structure

```
InboxPilot-Agentic-App/
│
├── core/                          # Core business logic (inboxpilot package)
│   ├── __init__.py
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── fetch_agent.py        # Email ingestion (IMAP + demo)
│   │   ├── classify_agent.py     # Groq LLM classification
│   │   └── respond_agent.py      # Groq LLM draft generation
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── imap_tool.py          # IMAP fetch (demo + real)
│   │   ├── calendar_tool.py      # Free slot suggestions
│   │   ├── draft_tool.py         # Save drafts to disk
│   │   ├── search_tool.py        # Mock web search
│   │   └── style_tool.py         # Writing style samples
│   ├── orchestrator.py           # LangGraph state machine (monolith)
│   ├── cli.py                    # inboxpilot CLI (check/review/config/learn/stats)
│   ├── db.py                     # In-memory DB + JSON persistence
│   ├── models.py                 # Pydantic data models
│   ├── state.py                  # LangGraph InboxState TypedDict
│   └── config_loader.py          # YAML config + .env loader
│
├── a2a/                          # Shared A2A protocol library
│   ├── __init__.py
│   ├── models.py                 # AgentCard, Task, A2ARequest/Response
│   ├── server.py                 # FastAPI base server (JSON-RPC dispatcher)
│   ├── client.py                 # Async HTTP client with 3x retry
│   └── kafka_bus.py              # Kafka PlatformBus for PaaS messaging
│
├── services/                     # Distributed microservices
│   ├── __init__.py
│   ├── fetch-service/
│   │   ├── __init__.py
│   │   ├── main.py               # A2A server wrapping fetch_agent
│   │   └── Dockerfile
│   ├── classify-service/
│   │   ├── __init__.py
│   │   ├── main.py               # A2A server wrapping classify_agent
│   │   └── Dockerfile
│   ├── respond-service/
│   │   ├── __init__.py
│   │   ├── main.py               # A2A server wrapping respond_agent
│   │   └── Dockerfile
│   ├── supervisor/
│   │   ├── __init__.py
│   │   ├── graph.py              # Distributed LangGraph with A2A nodes
│   │   ├── main.py               # PaaS master node (Kafka + repo-server)
│   │   ├── cli.py                # inboxpilot-dist CLI
│   │   └── Dockerfile
│   └── agent-node/
│       ├── main.py               # Generic PaaS agent runtime (Kafka consumer)
│       └── Dockerfile
│
├── repo-server/
│   ├── main.py                   # PaaS configuration repository server
│   └── Dockerfile
│
├── scripts/                      # Local dev helper scripts
│   ├── run_all_services.py       # Start all 4 A2A services locally
│   ├── start_fetch.py
│   ├── start_classify.py
│   ├── start_respond.py
│   └── start_supervisor.py
│
├── config.yaml                   # Application configuration
├── main.py                       # Alt entry point (python main.py)
├── pyproject.toml                # Package metadata + dependencies
├── docker-compose.yml            # PaaS orchestration (6 containers)
├── Dockerfile.base               # Shared base image for A2A services
├── docker-base-setup.sh          # Script to generate Dockerfiles
├── requirements.txt              # Minimal dependencies
└── .env                          # Credentials (not committed)
```

\newpage

# Technology Stack

| Layer                   | Technology                                           |
|-------------------------|------------------------------------------------------|
| LLM Provider            | Groq (Llama 3.3 70b + Llama 3.1 8b) -- free tier    |
| Agent Orchestration     | LangGraph `StateGraph`                               |
| Inter-Agent Protocol    | Google A2A (JSON-RPC 2.0 over HTTP)                  |
| Microservice Framework  | FastAPI + Uvicorn                                    |
| HTTP Client             | httpx (async, with retry)                            |
| Data Models             | Pydantic v2                                          |
| CLI                     | Click + Rich                                         |
| Message Broker          | Apache Kafka (confluent-kafka Docker images)         |
| Coordination            | Apache Zookeeper                                     |
| Containerization        | Docker + Docker Compose                              |
| Email                   | IMAP (imaplib with SSL)                              |
| Configuration           | YAML (pyyaml) + .env (python-dotenv)                 |
| Persistence             | JSON file (simulated database)                       |
| Language                | Python 3.10+                                         |
| Package Management      | setuptools (pyproject.toml)                          |

\newpage

# Dependencies

## Core Dependencies (`pyproject.toml`)

| Package           | Version   | Purpose                               |
|-------------------|-----------|---------------------------------------|
| `langgraph`       | >= 0.2.0  | State machine orchestration           |
| `langchain-groq`  | >= 0.1.0  | Groq LLM integration                 |
| `langchain-core`  | >= 0.2.0  | LangChain base abstractions          |
| `pydantic`        | >= 2.0.0  | Data validation and serialization     |
| `pyyaml`          | >= 6.0    | YAML configuration parsing            |
| `click`           | >= 8.1.0  | CLI argument parsing                  |
| `rich`            | >= 13.0.0 | Terminal formatting and tables         |
| `python-dotenv`   | >= 1.0.0  | Environment variable loading          |

## Distributed Dependencies (optional `[distributed]`)

| Package           | Version   | Purpose                               |
|-------------------|-----------|---------------------------------------|
| `fastapi`         | >= 0.115.0| HTTP API framework                    |
| `uvicorn[standard]`| >= 0.30.0| ASGI server                          |
| `httpx`           | >= 0.27.0 | Async HTTP client                     |

## PaaS Dependencies (runtime)

| Package           | Purpose                                        |
|-------------------|-------------------------------------------------|
| `kafka-python`    | Kafka producer/consumer                        |
| `confluent-kafka` | Docker images for Kafka and Zookeeper           |

\newpage

# Appendix A: Email Category Decision Matrix

```
                    ┌─────────────────────────┐
                    │    Incoming Email         │
                    └───────────┬──────────────┘
                                │
                    ┌───────────▼──────────────┐
                    │  LLM Classification       │
                    │  (Groq Llama 3.3 70b)     │
                    └───────────┬──────────────┘
                                │
              ┌─────────────────┼─────────────────┐
              │                 │                   │
         Needs Reply       Auto-Archive          Flag
              │                 │                   │
    ┌─────────┴────┐    ┌──────┴──────┐    ┌──────┴─────┐
    │urgent-action │    │ newsletter  │    │  personal   │
    │meeting-req   │    │ notification│    │             │
    └──────┬───────┘    │ spam        │    └─────────────┘
           │            └─────────────┘
    ┌──────▼───────┐
    │ Draft Reply   │
    │ (Llama 3.1 8b)│
    └──────┬───────┘
           │
    ┌──────▼───────┐
    │ Save to DB    │
    │ + demo_drafts/│
    └──────┬───────┘
           │
    ┌──────▼───────────┐
    │ Await Human       │
    │ Approval (review) │
    └──────────────────┘
```

# Appendix B: Environment Variables Reference

| Variable               | Required | Default                        | Purpose                              |
|------------------------|----------|--------------------------------|--------------------------------------|
| `GROQ_API_KEY`         | Yes      | --                             | Groq API key for LLM calls          |
| `INBOX_EMAIL`          | Prod     | --                             | Gmail address for IMAP               |
| `INBOX_PASSWORD`       | Prod     | --                             | Gmail App Password (16 chars)        |
| `FETCH_SERVICE_URL`    | Dist     | `http://fetch-service:8001`    | Fetch service URL                    |
| `CLASSIFY_SERVICE_URL` | Dist     | `http://classify-service:8002` | Classify service URL                 |
| `RESPOND_SERVICE_URL`  | Dist     | `http://respond-service:8003`  | Respond service URL                  |
| `SUPERVISOR_URL`       | Dist     | `http://localhost:8080`        | Supervisor URL for CLI               |
| `KAFKA_BOOTSTRAP_SERVERS`| PaaS  | `kafka:9092`                   | Kafka broker address                 |
| `REPO_URL`             | PaaS     | `http://repo:8000`             | Repository server URL                |
| `NODE_ROLE`            | PaaS     | `generic`                      | Agent node role                      |

# Appendix C: API Endpoints Reference

## Agent Services (Fetch :8001, Classify :8002, Respond :8003)

| Method | Endpoint                     | Description                    |
|--------|------------------------------|--------------------------------|
| GET    | `/.well-known/agent.json`    | A2A Agent Card (capabilities)  |
| GET    | `/health`                    | Liveness probe                 |
| POST   | `/a2a`                       | JSON-RPC 2.0 task dispatcher   |

## Supervisor (:5000 in Docker, :8080 locally)

| Method | Endpoint                     | Description                    |
|--------|------------------------------|--------------------------------|
| GET    | `/health`                    | Supervisor health check         |
| POST   | `/execute`                   | Broadcast task to Kafka bus     |

## Repository Server (:8000)

| Method | Endpoint                     | Description                    |
|--------|------------------------------|--------------------------------|
| GET    | `/config/{app_name}`         | Topology config for an app      |
| GET    | `/health`                    | Repository health check         |
