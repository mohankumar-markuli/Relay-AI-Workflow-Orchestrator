# Relay Architecture & System Design

## 1. High-Level Architecture

Relay separates **request intake (API)**, **durable state & queuing (Persistence)**, **background execution (Worker)**, **AI inference (Provider Adapter)**, and **operator visibility (Streamlit Console)**.

```mermaid
flowchart LR
    Ext["External Webhooks / Clients"] -->|"X-Relay-Secret / Bearer Token"| RL["Rate Limiter Middleware"]
    UI["Streamlit Console"] -->|"REST API"| RL
    RL --> API["FastAPI Server"]
    API -->|"Snapshot + Enqueue"| DB[("SQLite WAL / PostgreSQL")]
    Worker["Background Worker Loop"] -->|"CAS Lease + Persist-then-Advance"| DB
    Worker -->|"Idempotency-Key + Timeout"| World["Mock World / External HTTP"]
    Worker -->|"Token Bucket + Schema Repair"| AI["OpenRouter / Mock Adapter"]
```

## 2. Core Components

1. **FastAPI REST Layer (`src/api/`)**:
   - Validates Bearer tokens (`Authorization: Bearer <token>`) and per-workflow webhook secrets (`X-Relay-Secret` via `hmac.compare_digest`).
   - Enforces inbound **Token Bucket Rate Limiting** (`RATE_LIMIT_REQUESTS_PER_MINUTE`), returning `429 Too Many Requests` with `X-RateLimit-*` and `Retry-After` headers.
   - Never executes workflows inline; every trigger snapshots the published workflow definition onto `runs` and inserts a `queue_jobs` row.
2. **Orchestration Engine (`src/engine/`)**:
   - **Catalog & Validator**: Validates draft definitions against `relay-capstone-main/data/node_catalog.json` before publishing.
   - **Template Resolver**: Strict dotted-path lookup (`{{trigger.body.*}}`, `{{nodes.*.output.*}}`); missing paths fail the step instead of silently rendering empty strings.
   - **Step Runner**: Implements **persist-then-advance** semantics, `max_steps` / `timeout_seconds` / `max_ai_tokens` caps, cooperative cancellation, and engine-enforced `approval` gating for `order_action`.
3. **Durable Worker (`src/worker/runner.py`)**:
   - Polls `queue_jobs` using atomic Compare-And-Swap (`UPDATE ... WHERE id = ? AND status = 'pending'`) with a lease (`worker_lease_seconds`).
   - Reclaims expired leases on every tick so a crashed (`kill -9`) worker's in-flight runs are automatically recovered.
   - Ticks `schedules` for cron-triggered workflows.
4. **AI Provider Adapter (`src/ai/provider.py`)**:
   - Abstracts `OpenRouterProvider` and `MockAIProvider` behind `AIProvider`.
   - Enforces outbound rate limiting (`AI_RATE_LIMIT_RPM`), request timeouts (`AI_TIMEOUT_SECONDS`), JSON Schema validation, and 1 automatic repair retry with the validation error appended.

## 3. Data Model

- **`workflows`**: `id`, `name`, `description`, `status` (`draft` | `published`), `definition` (JSON), timestamps.
- **`runs`**: `run_id`, `workflow_id`, `definition_snapshot` (immutable copy captured at trigger time), `status`, `trigger_type`, `input_data`, `current_node_id`, `steps_executed`, `ai_tokens_used`, `error`, `cancel_requested`, timestamps.
- **`steps`**: `id`, `run_id`, `node_id`, `node_type`, `sequence`, `status`, `attempt`, `resolved_input`, `output`, `error`, `tokens_prompt`, `tokens_completion`, `idempotency_key`, timing. Indexed on `(run_id, sequence)`.
- **`approvals`**: `id`, `run_id`, `node_id`, `message`, `status` (`pending` | `approved` | `rejected` | `cancelled`), `decided_by`, `decided_at`.
- **`queue_jobs`**: `id`, `run_id`, `status` (`pending` | `leased` | `done`), `available_at`, `lease_owner`, `lease_expires_at`, `attempts`.
- **`schedules`**: `id`, `workflow_id`, `cron`, `next_fire_at`, `enabled`.

## 4. Run State Machine

```mermaid
stateDiagram-v2
    [*] --> queued: Trigger / Webhook / Schedule
    queued --> running: Worker claims lease
    queued --> cancelled: POST /runs/{id}/cancel
    running --> waiting_approval: Approval node reached
    running --> succeeded: Next node is null
    running --> failed: Step error or cap exceeded
    running --> cancelled: Cooperative cancel_requested
    waiting_approval --> queued: POST /approvals/{id}/approve
    waiting_approval --> cancelled: POST /approvals/{id}/reject or /cancel
```

## 5. Crash Recovery & Exactly-Once Side Effects

### The Crash Window
The critical failure window occurs **after** an external side-effect call (`notify`, `order_action`, mutating `http_request`) succeeds on the target service, **but before** the worker commits the `StepModel` completion to the database.

### Recovery Design
1. **Before Execution**: The engine persists a `StepModel` (`status='running'`, `sequence=N`, `idempotency_key='{run_id}:{node_id}:{sequence}'`).
2. **Stable Key**: The idempotency key intentionally **excludes the attempt number** so retries and post-crash resumes send the exact same key for that step execution.
3. **On Resume**: When a new worker reclaims the expired lease, it sees `current_node_id` has not advanced. It re-executes the step with `{run_id}:{node_id}:{sequence}`. If the prior attempt never reached the external service, it executes now; if it did, the service's idempotency ledger absorbs the replay and returns the cached response.
4. **Durable Delays**: `delay` nodes persist `status='waiting'` and `available_at = now + seconds` on `queue_jobs`, releasing the worker immediately. Crashes during a delay resume cleanly once `available_at` passes.

## 6. Major Design Decisions & Trade-Offs

| Decision | Options Considered | Trade-Offs | Choice & Rationale |
|---|---|---|---|
| **Database & Queue** | Redis + Celery vs. PostgreSQL vs. SQLite WAL | Redis/Celery adds broker ops overhead; SQLite WAL is single-node only | **SQLAlchemy + SQLite WAL (swappable to PostgreSQL via `DATABASE_URL`)**. Zero-config local durability with atomic CAS leasing and clean migration path to `SELECT ... FOR UPDATE SKIP LOCKED`. |
| **Rate Limiting** | Fixed window vs. Sliding window vs. Token Bucket | Fixed window allows boundary bursts; Token Bucket smooths traffic and supports controlled bursts | **Thread-safe Token Bucket (`TokenBucketRateLimiter`)** for both inbound API (`429`) and outbound OpenRouter calls. |
| **Worker Topology** | In-process async task vs. Separate worker process | In-process is simpler to start; separate process isolates crashes and proves durability | **Separate worker process (`python -m src.worker.runner`)** by default, with `WORKER_EMBEDDED=true` option for single-process convenience. |
| **Durable Delay** | `time.sleep()` in worker vs. `available_at` queue scheduling | `time.sleep()` blocks worker slots and loses state on `kill -9` | **Queue-scheduled `available_at` + `waiting` step** so delays are non-blocking and 100% crash-safe. |
| **Approval Gating** | Prompt-based instruction vs. Engine DB check | Prompt-only gates can be bypassed by prompt injection | **Engine-level `ApprovalModel` query** before executing any `requires_approval: true` node; AI outputs can never create approval rows. |
