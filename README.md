# Relay — AI Workflow Orchestrator

A production-grade, durable AI workflow orchestration platform built with **FastAPI**, **SQLAlchemy**, **OpenRouter**, and **Streamlit**.

Relay defines workflows as typed node graphs, triggers runs via authenticated webhooks, manual APIs, or cron schedules, executes steps durably in a background worker with crash recovery and idempotency keys, enforces JSON Schema validation on AI outputs, and gates sensitive actions behind human approvals.

## Key Features

- **Draft → Publish Lifecycle & Snapshots**: Catalog-validated publishing (`node_catalog.json`) and immutable per-run `definition_snapshot` isolation.
- **Durable Queue & Crash Recovery**: Lease-based `queue_jobs` table with atomic Compare-And-Swap claiming, expired-lease reclamation, and **persist-then-advance** step execution.
- **Exactly-Once Side Effects**: Stable `{run_id}:{node_id}:{sequence}` `Idempotency-Key` headers reused across retries and crash resumes.
- **AI Nodes & NL Compiler**: OpenRouter adapter with `jsonschema` validation, 1-shot repair retry, token accounting, and a Natural Language Workflow Compiler (`POST /workflows/compile`).
- **Engine-Enforced Guardrails**: Prompt-injection-resistant `approval` gates for `order_action`, `max_steps` / `timeout_seconds` / `max_ai_tokens` caps, and strict template resolution.
- **Rate Limiting & Resilience**: Inbound Token Bucket API rate limiting (`429` + `X-RateLimit-*` headers), outbound AI rate limiting, and exponential-backoff retries with timeouts.
- **Streamlit Operations Console**: Interactive UI for workflows, step traces, approval decisions, NL compilation, and chaos testing.

## Documentation

- [Installation Guide](docs/installation.md) — Prerequisites and virtual environment setup
- [Environment Setup](docs/setup.md) — `.env` variables, OpenRouter key, and seed workflows
- [Architecture & System Design](docs/architecture.md) — Diagrams, data model, state machine, crash recovery, and design trade-offs
- [Workflows & Guardrails](docs/workflow.md) — Lifecycle, node types, approvals, and caps
- [Project Structure](docs/project_structure.md) — Module responsibilities
- [Execution & Demo Guide](docs/execution.md) — Running API, worker, UI, smoke tests, and kill-and-resume drill

## Quick Start

```powershell
# 1. Create & activate venv, install dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env

# 2. Run unit & integration tests
pytest -v

# 3. Start services (in separate terminals)
python relay-capstone-main/scripts/mock_world.py --port 9210
uvicorn src.api.app:app --host 0.0.0.0 --port 8080
python -m src.worker.runner
streamlit run src/ui/streamlit_app.py --server.port 8501
```
