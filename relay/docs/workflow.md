# Workflow Lifecycle, Nodes, and Guardrails

## 1. Draft → Publish Lifecycle

1. **Create Draft (`POST /workflows`)**: Stores the workflow JSON in `status: "draft"`.
2. **Update Draft (`PUT /workflows/{id}`)**: Edits the definition and resets status to `"draft"`.
3. **Publish (`POST /workflows/{id}/publish`)**: Validates the definition against `relay-capstone-main/data/node_catalog.json`:
   - Rejects unknown `node.type` (`unknown_node_type`)
   - Rejects missing required `params` or invalid `enum` values (`missing_required_param`, `invalid_param_value`)
   - Rejects invalid `entry` or `next`/`on_true`/`on_false` references (`invalid_entry`, `invalid_reference`)
   - Validates `ai` node `output_schema` as valid JSON Schema
   - **Allows backward-jump loops** (bounded at runtime by `limits.max_steps`)
4. **Trigger (`POST /workflows/{id}/trigger` or `POST /hooks/{id}`)**: Only `"published"` workflows can be triggered. At trigger time, the definition is **snapshotted** onto `runs.definition_snapshot` so later edits do not affect in-flight runs.

## 2. Supported Trigger & Node Types

- **Triggers**: `webhook` (requires `X-Relay-Secret`), `manual`, `schedule` (5-field cron expression).
- **Nodes**:
  - `http_request`: Calls external HTTP endpoints with timeout & retry; mutating methods (`POST`, `PUT`, `DELETE`) send `Idempotency-Key`.
  - `condition`: Evaluates `equals`, `not_equals`, `greater_than`, `less_than`, `contains` and routes to `on_true` or `on_false`.
  - `delay`: Non-blocking durable pause via `queue_jobs.available_at`.
  - `notify`: Sends `email` or `chat` messages to the mock world with `Idempotency-Key`.
  - `ai`: Calls OpenRouter (or mock adapter), validates output against `output_schema`, retries once with validation error feedback, and records prompt/completion tokens.
  - `approval`: Pauses run in `waiting_approval` until approved (`POST /approvals/{id}/approve`) or rejected (`POST /approvals/{id}/reject`).
  - `order_action`: Executes `refund` or `replacement` with `Idempotency-Key`.

## 3. Engine Guardrails

- **Approval Gate as Data**: `order_action` checks `approvals` in the database for an `"approved"` record in the same `run_id`. Prompt-injection payloads cannot bypass this gate.
- **Step & Token Caps**: Before each node, the engine enforces `limits.max_steps`, `limits.timeout_seconds`, and `limits.max_ai_tokens`.
- **Strict Template Resolution**: Unresolvable `{{...}}` paths fail the step immediately with `TemplateResolutionError`.
