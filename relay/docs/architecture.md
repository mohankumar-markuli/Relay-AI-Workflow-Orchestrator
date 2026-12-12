# Relay Architecture & System Design

## 1. System Overview

Relay is a durable, AI-first workflow orchestration platform built on **FastAPI**, **MongoDB**, **OpenRouter**, and **Streamlit**. It cleanly separates HTTP intake, business use cases, persistence, durable background execution, AI inference, and operator visibility.

```mermaid
flowchart LR
    Clients["Webhooks / API Clients"] -->|"X-Relay-Secret / Bearer Token"| RL["Token Bucket Rate Limiter"]
    UI["Streamlit Console"] -->|"REST API"| RL
    RL --> API["FastAPI Routes (src/api/)"]
    API --> SVC["Application Services (src/services/)"]
    SVC --> REPO["MongoDB Repositories (src/db/)"]
    REPO --> MONGO[("MongoDB 7 / Atlas M0")]
    WORKER["Durable Worker Loop (src/worker/)"] -->|"Atomic findOneAndUpdate Lease"| MONGO
    WORKER -->|"Persist-then-Advance"| ENGINE["RunExecutor State Machine (src/engine/)"]
    ENGINE -->|"Idempotency-Key + Timeout"| WORLD["Mock World / External HTTP"]
    ENGINE -->|"Outbound Rate Limit + Schema Repair"| AI["OpenRouter / Mock Adapter (src/ai/)"]
```

## 2. Layered Module Architecture

| Layer | Directory | Responsibility |
|---|---|---|
| **API (Transport)** | `src/api/` | Thin HTTP routes, Pydantic request/response schemas, Bearer & webhook secret auth, `429` rate-limit middleware, secret redaction (`***redacted***`). |
| **Services (Use Cases)** | `src/services/` | Workflow draft/publish lifecycle, run triggering with definition snapshotting, cooperative cancellation, approval decision orchestration. |
| **Engine (State Machine)** | `src/engine/` | Catalog loader, publish validator, strict `{{...}}` template resolver, node executors (`http_request`, `condition`, `delay`, `notify`, `ai`, `approval`, `order_action`), and `RunExecutor`. |
| **Persistence (MongoDB)** | `src/db/` | Shared `MongoClient` + index bootstrap (`mongo.py`), repository facade (`repositories.py`), idempotent seed loader (`seed.py`). |
| **Worker (Scheduler & Loop)** | `src/worker/` | Lease acquisition, expired-lease reclamation, cron schedule ticker (`croniter`), runs standalone (`python -m src.worker.runner`) or embedded (`WORKER_EMBEDDED=true`). |
| **AI Adapter & Compiler** | `src/ai/` | `AIProvider` interface, rate-limited `OpenRouterProvider`, deterministic `MockAIProvider`, and Natural Language Workflow Compiler (`compiler.py`, `eval_compiler.py`). |
| **Console UI** | `src/ui/` | Streamlit operator console for workflows, live traces, approvals, NL compiler, and mock-world chaos controls. |

## 3. MongoDB Document Model

Relay uses **5 collections** in MongoDB, designed around single-document atomicity:

1. **`workflows`** (`_id = workflow_id`)
   - Stores `name`, `description`, `status` (`draft` | `published`), full JSON `definition`, `created_at`, `updated_at`.
   - Indexes: `(status)`, `(created_at DESC)`.
2. **`runs`** (`_id = run_id`)
   - Stores `workflow_id`, immutable `definition_snapshot`, `status`, `trigger_type`, `input`, `current_node_id`, `steps_executed`, `ai_tokens_used`, `error`, `cancel_requested`, timestamps, and an **embedded `steps[]` array** where `steps[i]` is execution sequence `i + 1`.
   - Because `runs` and `steps[]` live in one document, persisting step completion and advancing `current_node_id` / `steps_executed` happen in a **single atomic `update_one`** — no multi-document transaction required.
   - Indexes: `(workflow_id, created_at DESC)`, `(status, created_at DESC)`.
3. **`approvals`** (`_id = apr_<run_suffix>_<sequence>`)
   - Deterministic ID makes approval creation idempotent across crash-resumes.
   - Stores `run_id`, `node_id`, `sequence`, resolved `message`, `status` (`pending` | `approved` | `rejected` | `cancelled`), `decided_by`, `decided_at`.
   - Indexes: `(status, created_at DESC)`, `(run_id)`.
4. **`queue_jobs`** (`_id = run_id`)
   - One job document per run; enqueueing is an upsert so duplicate wake-ups collapse cleanly.
   - Stores `status` (`pending` | `leased` | `done`), `available_at`, `lease_owner`, `lease_expires_at`, `attempts`.
   - Indexes: `(status, available_at ASC)`, `(status, lease_expires_at ASC)`.
5. **`schedules`** (`_id = sch_<workflow_id>`)
   - Stores `workflow_id` (unique), `cron`, `next_fire_at`, `enabled`.
   - Workers advance `next_fire_at` via Compare-And-Set so two workers never double-fire a cron tick.

## 4. Run State Machine

```mermaid
stateDiagram-v2
    [*] --> queued: Manual / Webhook / Schedule Trigger
    queued --> running: Worker claims lease
    queued --> cancelled: POST /runs/{id}/cancel
    running --> waiting_approval: Approval node reached
    running --> succeeded: Next node is null
    running --> failed: Step failure or cap exceeded
    running --> cancelled: Cooperative cancel_requested
    waiting_approval --> running: POST /approvals/{id}/approve + worker resume
    waiting_approval --> cancelled: POST /approvals/{id}/reject or /cancel
```

## 5. Durability, Crash Recovery & Exactly-Once Side Effects

### The Crash Window
The hardest failure window in any workflow engine is **after** an external side effect (`notify`, `order_action`, mutating `http_request`) succeeds on the remote system, **but before** the worker writes the step result to the database.

### How Relay Guarantees Exactly-Once Execution
1. **Pre-Execution Step Write**: Before calling any external API, `RunExecutor` appends `steps[n]` with `status: "running"` and `idempotency_key: "{run_id}:{node_id}:{sequence}"`.
2. **Attempt-Free Stable Key**: The idempotency key includes `sequence` (so legitimate loop iterations get distinct keys) but **never** includes the retry `attempt` number. Retries and crash-resumes send the exact same key.
3. **Atomic Persist-Then-Advance**: On success, `RunRepository.complete_step()` updates `steps.{n}` AND increments `steps_executed` AND sets `current_node_id = next_node_id` in one atomic MongoDB `update_one` conditioned on `steps_executed == n`.
4. **Optimistic Fencing Against Zombie Workers**: Because every engine write filters on `steps_executed == n`, a slow/zombie worker whose lease expired cannot overwrite progress made by a worker that reclaimed the run.
5. **Lease Reclamation**: On every poll tick, workers run `reclaim_expired()`, moving any `leased` job with `lease_expires_at < now` back to `pending`. On resume, the new worker finds `steps[n]` still in `running`, re-executes the call with the same `Idempotency-Key`, and the external service's replay ledger absorbs the duplicate.
6. **Non-Blocking Durable Delays**: `delay` nodes set `steps[n].status = "waiting"` with `resume_at = now + seconds` and release the queue job with `available_at = resume_at`. Killing the worker mid-delay loses zero state.

## 6. Rate Limiting & Resilience

- **Inbound API Rate Limiter**: Thread-safe `TokenBucketRateLimiter` (`src/core/rate_limiter.py`) applied via FastAPI middleware per client IP (`RATE_LIMIT_REQUESTS_PER_MINUTE`). Returns `429 Too Many Requests` with `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and `Retry-After`.
- **Outbound AI Rate Limiter**: `OpenRouterProvider` acquires tokens from a dedicated `AI_RATE_LIMIT_RPM` bucket before calling OpenRouter, preventing 429 storms.
- **Timeouts & Exponential Backoff**: Every external HTTP call (`httpx`) and LLM call enforces strict timeouts (`DEFAULT_HTTP_TIMEOUT_SECONDS`, `AI_TIMEOUT_SECONDS`). Transient errors (timeouts, network failures, HTTP 429/5xx) retry with exponential backoff (`retry_base_delay_seconds * 2^k`) while renewing the worker lease; deterministic 4xx errors fail immediately.

## 7. Major Design Decisions & Trade-Offs

| Decision | Options Considered | Trade-Offs | Choice & Rationale |
|---|---|---|---|
| **Primary Database** | MongoDB (NoSQL) vs. PostgreSQL / SQLite (SQL) | SQL offers strict relational joins and `SELECT ... FOR UPDATE SKIP LOCKED`; MongoDB stores arbitrary workflow JSON definitions, dynamic step inputs/outputs, and embedded traces natively with single-document atomicity | **MongoDB (Atlas M0 free tier / local MongoDB 7)**. Workflow definitions, resolved inputs, and schema-driven AI outputs are inherently hierarchical JSON documents. Embedding `steps[]` in `runs` gives atomic persist-then-advance without multi-document transactions. SQL remains a documented alternative behind the repository layer. |
| **Queue Backend** | Redis + Celery vs. RabbitMQ vs. MongoDB `queue_jobs` | Dedicated brokers add infrastructure cost and split-brain failure modes between broker and DB | **MongoDB `queue_jobs` with `findOneAndUpdate` leasing**. Keeps queue and state in one datastore, survives restarts, and deploys free on Atlas M0 + Render. |
| **Worker Topology** | Embedded thread vs. Separate process | Separate process isolates crashes and scales horizontally; free web tiers (Render Free) don't include free background workers | **Supports both via `WORKER_EMBEDDED`**. `false` (separate process) for local/Docker/production; `true` for zero-cost Render Free deployment. |
| **Approval Gating** | Prompt instructions vs. Engine DB check | Prompt instructions are trivially bypassed by prompt injection (`pay_inject_001`) | **Engine-enforced `approvals` query** before any `requires_approval: true` node. AI outputs can never create or approve records. |
| **Secret Hygiene** | Returning raw definitions vs. Redacting secrets | Raw definitions risk leaking webhook secrets in console/logs | **`redact_definition()` masks `trigger.secret` as `***redacted***`** on all API responses while preserving the stored secret on draft round-trips. |

## 8. SQL Alternative (Reference Comparison)

If an organization already standardizes on PostgreSQL (e.g., Neon Free Tier):
- Replace `src/db/mongo.py` and `src/db/repositories.py` with SQLAlchemy repositories implementing the same method signatures (`WorkflowRepository`, `RunRepository`, `ApprovalRepository`, `QueueRepository`, `ScheduleRepository`).
- Use `JSONB` columns for `definition_snapshot`, `resolved_input`, and `output`, a normalized `steps` table indexed on `(run_id, sequence)`, and `SELECT ... FOR UPDATE SKIP LOCKED` on `queue_jobs`.
- Neither `src/api/`, `src/services/`, `src/engine/`, nor `src/worker/` needs to change because all persistence is isolated behind `Repositories`.
