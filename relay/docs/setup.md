# Environment Setup & Configuration

## 1. Create `.env`

Copy `.env.example` to `.env` in the repository root:

```powershell
Copy-Item .env.example .env
```

> **Security Note:** `.env` is listed in `.gitignore`. Never commit real API keys or secrets.

## 2. Environment Variables

| Variable | Default | Description |
|---|---|---|
| `RELAY_API_TOKEN` | `relay-demo-token` | Bearer token for platform REST endpoints |
| `DATABASE_URL` | `sqlite:///./relay.db` | SQLAlchemy connection string (SQLite WAL or PostgreSQL) |
| `MOCK_WORLD_URL` | `http://localhost:9210` | Base URL for `mock_world.py` |
| `OPENROUTER_API_KEY` | `""` | Your OpenRouter API key (required when `AI_PROVIDER_MODE=openrouter`) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter API base URL |
| `OPENROUTER_MODEL` | `google/gemini-2.0-flash-001` | Default LLM model for `ai` nodes and NL compiler |
| `AI_PROVIDER_MODE` | `openrouter` | `openrouter` for live LLM calls, `mock` for deterministic offline testing |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` | `120` | Inbound API Token Bucket limit per client IP |
| `AI_RATE_LIMIT_RPM` | `30` | Outbound OpenRouter Token Bucket limit |
| `DEFAULT_HTTP_TIMEOUT_SECONDS` | `10.0` | Timeout for `http_request`, `notify`, and `order_action` |
| `AI_TIMEOUT_SECONDS` | `30.0` | Timeout for OpenRouter LLM requests |
| `WORKER_LEASE_SECONDS` | `30` | Lease duration before a crashed worker's job is reclaimed |
| `WORKER_EMBEDDED` | `false` | Set `true` to run the worker inside the API process (use `false` for separate worker process) |

## 3. Initial Data Seeding

On startup, `src/db/seed.py` automatically loads `relay-capstone-main/data/seed_workflows.json` as **Published** workflows:
1. `wf_support_triage` (webhook, AI classification + approval-gated refund)
2. `wf_expense_approval` (webhook, deterministic condition + approval gate)
3. `wf_slow_fulfillment` (manual, 20s durable delay for kill-and-resume drill)
4. `wf_runaway` (manual, polling loop capped at `max_steps: 12`)
