# Workflow Lifecycle, Nodes, and Guardrails

## 1. Draft -> Publish Lifecycle & Snapshots

1. **Create Draft (`POST /workflows`)**: Stores a workflow document in `workflows` with `status: "draft"`.
2. **Update Draft (`PUT /workflows/{id}`)**: Updates the definition, preserves existing webhook secrets if the client submits the masked placeholder `***redacted***`, and resets status to `"draft"`.
3. **Publish (`POST /workflows/{id}/publish`)**: Validates the definition against `data/node_catalog.json`:
   - Rejects unknown `node.type` (`unknown_node_type`)
   - Rejects missing required `params` or invalid `enum` values (`missing_required_param`, `invalid_param_value`)
   - Rejects nonexistent `entry` or `next`/`on_true`/`on_false` targets (`invalid_entry`, `invalid_reference`)
   - Checks `ai` node `output_schema` with `jsonschema.Draft202012Validator.check_schema`
   - **Permits backward-jump loops** (bounded at runtime by `limits.max_steps`)
4. **Trigger (`POST /workflows/{id}/trigger` or `POST /hooks/{id}`)**: Only `"published"` workflows can be triggered (`409` otherwise). At trigger time, the definition is copied into `runs.definition_snapshot` so later workflow edits never alter in-flight runs.

## 2. Triggers & Node Types

- **Triggers**:
  - `webhook`: Protected by per-workflow `X-Relay-Secret` header (`401` missing, `403` wrong).
  - `manual`: Authenticated via platform `Authorization: Bearer <token>`.
  - `schedule`: 5-field cron expression ticked by the worker (`croniter`).
- **Nodes**:
  - `http_request`: External HTTP call with strict timeout & transient retries; non-GET methods carry `Idempotency-Key`.
  - `condition`: Evaluates `equals`, `not_equals`, `greater_than`, `less_than`, `contains` and routes to `on_true` or `on_false`.
  - `delay`: Non-blocking durable pause scheduled via `queue_jobs.available_at`.
  - `notify`: Sends `email` (`POST /email/send`) or `chat` (`POST /chat/message`) to the mock world with `Idempotency-Key`.
  - `ai`: Calls OpenRouter (or mock adapter), validates JSON against `output_schema`, retries once with the validation error appended, and records prompt/completion tokens.
  - `approval`: Creates an idempotent `approvals` record and parks the run in `waiting_approval`.
  - `order_action`: Executes `refund` or `replacement` with `Idempotency-Key`.

## 3. Engine-Enforced Guardrails

- **Approval Gate as Data**: Any node with `requires_approval: true` in `node_catalog.json` (`order_action`) requires an `"approved"` document in `approvals` for the current `run_id`. Prompt-injection payloads (`pay_inject_001`) and hand-crafted bypass workflows are blocked at runtime.
- **Caps**: Before each step, `RunExecutor` enforces `limits.max_steps`, `limits.timeout_seconds`, and `limits.max_ai_tokens`.
- **Strict Templates**: Missing `{{trigger.body.*}}` or `{{nodes.*.output.*}}` paths fail the step immediately with `TemplateResolutionError`.
- **Secret Hygiene**: `trigger.secret` is masked as `***redacted***` in all API responses and never appears in traces or console views.
