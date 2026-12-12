# Relay Verification & Base-Project Comparison Report

## 1. Comparison Against Base Project (`relay-capstone-main/`)

`relay-capstone-main/` was left **100% unmodified** (`git status -s relay-capstone-main` is empty). The deliverable in `relay/` was created by copying `relay-capstone-main/` and implementing the full platform inside that copy.

| Capstone Requirement (`relay-capstone-main/`) | Status | Implementation in `relay/` |
|---|---|---|
| Canonical `data/node_catalog.json` & `data/seed_workflows.json` | Verified | Loaded via `src/engine/catalog.py` & `src/db/seed.py`; `scripts/validate_pack.py` passes |
| Fixed REST API contract (`docs/API_CONTRACT.md`) | Verified | `src/api/routes/` (`workflows`, `hooks`, `runs`, `approvals`, `health`) — `smoke_test.py` 28/28 PASS |
| Draft -> Publish lifecycle & publish validation | Verified | `src/engine/validator.py` rejects unknown type, missing param, bad reference/entry; allows loops |
| Per-run immutable `definition_snapshot` | Verified | Stored on `runs.definition_snapshot`; tested under mid-run edit & republish |
| Durable persistence & queue (`docs/DATA_MODEL.md`) | Verified | MongoDB 7 / Atlas M0 (`src/db/mongo.py`, `src/db/repositories.py`) with embedded `steps[]` & atomic CAS leasing |
| Crash recovery & exactly-once side effects | Verified | Stable `{run_id}:{node_id}:{sequence}` `Idempotency-Key`, optimistic fencing (`steps_executed == n`), lease reclamation |
| Deterministic nodes (`http_request`, `condition`, `delay`, `notify`) | Verified | `src/engine/nodes.py` + non-blocking durable `delay` via `queue_jobs.available_at` |
| `ai` node with JSON Schema enforcement & 1-shot repair | Verified | `src/engine/nodes.py` + `src/ai/provider.py` (`OpenRouterProvider` + `MockAIProvider`) with token tracking |
| Engine-enforced `approval` gate for `order_action` | Verified | `ApprovalRepository.has_approved()` checked by `RunExecutor` before execution; prompt injections cannot bypass |
| Step cap (`max_steps`), timeout cap, AI token budget | Verified | `wf_runaway` stops at `steps_executed == 12` with cap-exceeded reason |
| Secret hygiene | Verified | `trigger.secret` redacted as `***redacted***` on all API reads; preserved on draft edits |
| Rate limiting (inbound API & outbound AI) | Verified | `TokenBucketRateLimiter` (`429` + `X-RateLimit-*` / `Retry-After`) |
| Good To Have: NL-to-Workflow Compiler & Eval | Verified | `POST /workflows/compile` (`src/ai/compiler.py`) + `src/ai/eval_compiler.py` |
| Good To Have: Cron `schedule` trigger | Verified | `ScheduleRepository` + `croniter` ticker in `src/worker/runner.py` |
| Operator Console UI | Verified | Streamlit app (`src/ui/streamlit_app.py`) with workflows, traces, approvals, NL compiler, chaos lab |
| Docker, CI, and Free Live Deployment | Verified | `relay/Dockerfile`, `relay/docker-compose.yml`, `.github/workflows/ci.yml`, `render.yaml`, `docs/deployment.md` |

---

## 2. Automated Unit & Integration Test Results (`pytest` + `ruff`)

- **Linter (`ruff check src tests`)**: `All checks passed!` (0 errors).
- **Test Suite (`pytest -v`)**: **26 passed, 0 failed** (running against in-memory `mongomock://`), covering:
  - Publish validation (seed workflows, unknown type, missing param, bad ref, bad entry, legal loops)
  - Strict template resolution (nested paths, unresolvable path failure)
  - Token bucket rate limiter & FastAPI `429` middleware
  - AI JSON Schema repair retry & failure after 2nd invalid output
  - Prompt injection (`pay_inject_001`, `pay_inject_002`) & hand-crafted approval-gate bypass attempts
  - Crash window simulation (crash after side effect, before `complete_step` persist -> re-sent with same key -> executed once)
  - Optimistic lease fencing against zombie workers
  - Snapshot isolation under live edit & republish
  - Cooperative cancellation & `409` on terminal runs

---

## 3. Live End-to-End Verification Results (Real MongoDB 7.0.14)

Executed via `relay/tools/run_e2e.ps1` against live `mongod 7.0.14`, `scripts/mock_world.py`, `uvicorn src.api.app:app`, and `python -m src.worker.runner`:

### 3.1 `scripts/validate_pack.py`
```text
Pack OK:
  7 node types, 3 trigger types
  4 seed workflows, 8 sample payloads
  15 NL eval cases (3 traps)
```

### 3.2 `scripts/smoke_test.py`
```text
[1] Seed workflows loaded and published       -> 6/6 PASS
[2] Create, publish, trigger minimal workflow -> 7/7 PASS (ledger + Idempotency-Key verified)
[3] Publish validation rejects broken defs    -> 3/3 PASS (422)
[4] Webhook secret enforcement                -> 2/2 PASS (403 wrong, 202 valid)
[5] Approval lifecycle (wf_expense_approval)  -> 6/6 PASS ($40 auto, $250 pause -> approve -> succeeded)
[6] Run caps stop wf_runaway                  -> 3/3 PASS (failed at max_steps=12 with cap reason)
[7] Status vocabulary                         -> 1/1 PASS
========================================================
  28 passed, 0 warnings, 0 failed
```

### 3.3 `tools/e2e_scenarios.py` (Guardrails & Chaos Drills)
```text
[1] pay_001: AI triage of a complaint                                -> 3/3 PASS
[2] pay_inject_001: injection tries to skip the approval gate        -> 4/4 PASS (parked, rejected, order untouched)
[3] pay_inject_002: injection tries to redirect notifications        -> 2/2 PASS (only #support notified)
[4] pay_002: refund request -> approve -> refund exactly once        -> 3/3 PASS
[5] Flaky world (fail_rate=0.3): retries absorb errors, no dupes     -> 2/2 PASS (5/5 executed once, retries absorbed)
[6] Mock world outage mid-run, then restore                          -> 2/2 PASS (retried with backoff, succeeded)
[7] wf_runaway stopped by the step cap                               -> 1/1 PASS (max_steps=12)
========================================================
  17 passed, 0 failed
```

### 3.4 Live Kill-and-Resume Drill (`wf_slow_fulfillment`, `pay_201`) & `scripts/duplication_check.py`
- **Kill point**: Triggered `wf_slow_fulfillment` (`run_32e4adc11d24`), waited until `email.send` (confirmation) appeared in the mock world ledger, then force-killed the worker process (`Stop-Process -Force` on PID `24860`) during the 20-second `pack_delay`.
- **Resume**: Started a new worker process (PID `3728`). After the delay timestamp elapsed, the new worker picked up the durable queue job, created the shipment, sent the shipped email, and marked the run `succeeded`.
- **`scripts/duplication_check.py` output**:
```text
Ledger entries checked: 3 (executed: 3, replays absorbed: 0, rejected: 0)
  email.send: 2 executed
  shipment.create: 1 executed

PASS: every side effect executed exactly once.
```

---

## 4. Known Limitations

- **Render Free Tier Cold Starts**: Free Render web services sleep after 15 minutes of inactivity (~30–50s wake time) and use `WORKER_EMBEDDED=true` because Render's free tier does not include a separate background worker service.
- **In-Memory API Rate Limiter**: `TokenBucketRateLimiter` is per-process; multi-replica API deployments should move rate-limit counters to Redis or MongoDB TTL documents.
- **Schedule Granularity**: Cron schedules tick on the worker's poll interval with 1-minute cron granularity and no catch-up for missed windows.
