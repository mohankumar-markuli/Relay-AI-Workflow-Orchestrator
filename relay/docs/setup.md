# Environment Setup & `.env` Configuration

## 1. Create Your `.env` File

Inside the `relay/` directory, copy `.env.example` to `.env`:

```powershell
cd relay
Copy-Item .env.example .env
```

> **Security Rule:** `.env` is excluded by `.gitignore`. Never commit real API keys, MongoDB passwords, or tokens.

## 2. Required & Optional Environment Variables

| Variable | Required? | Default | Description |
|---|---|---|---|
| `MONGODB_URI` | **Yes** | `mongodb://localhost:27017` | Local MongoDB URI or MongoDB Atlas SRV connection string (`mongodb+srv://...`). Use `mongomock://` for in-memory pytest runs only. |
| `MONGODB_DB` | No | `relay` | MongoDB database name. |
| `RELAY_API_TOKEN` | **Yes** | `relay-demo-token` | Bearer token required in `Authorization: Bearer <token>` for platform REST APIs. Change to a strong random value in production. |
| `MOCK_WORLD_URL` | **Yes** | `http://localhost:9210` | Base URL of `scripts/mock_world.py`. |
| `OPENROUTER_API_KEY` | **Yes** *(for live AI)* | `""` | Your OpenRouter API key (`sk-or-v1-...`). Required when `AI_PROVIDER_MODE=openrouter`. |
| `AI_PROVIDER_MODE` | No | `openrouter` | Set to `openrouter` for live LLM execution, or `mock` for deterministic offline demos/tests. |
| `OPENROUTER_BASE_URL` | No | `https://openrouter.ai/api/v1` | OpenRouter OpenAI-compatible base URL. |
| `OPENROUTER_MODEL` | No | `google/gemini-2.0-flash-001` | Model slug used by `ai` nodes and `POST /workflows/compile`. |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | No | `120` | Inbound API Token Bucket limit per client IP. |
| `AI_RATE_LIMIT_RPM` | No | `30` | Outbound OpenRouter Token Bucket limit. |
| `DEFAULT_HTTP_TIMEOUT_SECONDS` | No | `10` | HTTP timeout for `http_request`, `notify`, and `order_action`. |
| `AI_TIMEOUT_SECONDS` | No | `30` | HTTP timeout for OpenRouter LLM requests. |
| `MAX_NODE_RETRIES` | No | `3` | Retry attempts on transient network/5xx/429 errors. |
| `RETRY_BASE_DELAY_SECONDS` | No | `1` | Base delay for exponential backoff between retries. |
| `WORKER_POLL_INTERVAL_SECONDS` | No | `0.5` | Queue polling interval when idle. |
| `WORKER_LEASE_SECONDS` | No | `30` | Lease timeout before a crashed worker's job is reclaimed. |
| `WORKER_EMBEDDED` | No | `false` | `false` = run separate worker process (`python -m src.worker.runner`); `true` = run worker inside API process (for Render Free tier). |
| `RELAY_API_URL` | UI only | `http://localhost:8080` | API URL used by the Streamlit console. |

## 3. Automatic Seed Data

On startup, `src/db/seed.py` idempotently loads `data/seed_workflows.json` into MongoDB as **Published** workflows:
1. `wf_support_triage` — Webhook (`whsec_triage_501`), AI classification -> conditional branch -> approval-gated refund or `#support` chat.
2. `wf_expense_approval` — Webhook (`whsec_expense_774`), deterministic amount check (> \$100 -> finance approval, <= \$100 -> auto-approve).
3. `wf_slow_fulfillment` — Manual trigger, email -> 20s durable delay -> shipment -> shipped email (built for the kill-and-resume drill).
4. `wf_runaway` — Manual trigger, infinite polling loop bounded by `limits.max_steps: 12`.
