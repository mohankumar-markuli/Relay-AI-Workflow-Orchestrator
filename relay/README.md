# Relay — AI Workflow Orchestrator

A production-grade, durable AI workflow orchestration platform built on **FastAPI**, **MongoDB**, **OpenRouter**, and **Streamlit** (extended directly from a copy of the `relay-capstone-main` pack).

## Key Capabilities

- **Draft -> Publish Lifecycle & Snapshots**: Catalog-validated publishing (`data/node_catalog.json`) and immutable per-run `definition_snapshot` isolation.
- **MongoDB Persistence & Durable Queue**: Single-document atomic `runs` + embedded `steps[]` trace, optimistic lease fencing (`steps_executed == n`), `findOneAndUpdate` job leasing, and automatic expired-lease reclamation.
- **Exactly-Once Side Effects**: Stable `{run_id}:{node_id}:{sequence}` `Idempotency-Key` headers reused across retries and crash resumes.
- **AI Nodes & NL Compiler**: OpenRouter adapter behind `AIProvider` with `jsonschema` validation, 1-shot repair retry, token accounting, and `POST /workflows/compile`.
- **Engine-Enforced Guardrails**: Prompt-injection-resistant `approval` gates for `order_action`, `max_steps` / `timeout_seconds` / `max_ai_tokens` caps, strict template resolution, and webhook secret redaction.
- **Rate Limiting & Resilience**: Inbound Token Bucket API rate limiting (`429` + `X-RateLimit-*` headers), outbound AI rate limiting, timeouts, and exponential-backoff retries.
- **Streamlit Console**: Interactive UI for workflows, step traces, approval decisions, NL compilation, and mock-world chaos controls.

## Documentation

| Document | Contents |
|---|---|
| [Installation](docs/installation.md) | Prerequisites, Python `.venv`, MongoDB options, dependency install |
| [Environment Setup](docs/setup.md) | `.env` reference, OpenRouter key, MongoDB URI, seed workflows |
| [Architecture & System Design](docs/architecture.md) | Diagrams, MongoDB document model, state machine, crash recovery, SQL alternative |
| [Workflows & Guardrails](docs/workflow.md) | Draft/publish lifecycle, node types, approvals, caps, secret hygiene |
| [Project Structure](docs/project_structure.md) | Module layout and responsibilities |
| [Execution & Demo Guide](docs/execution.md) | Local 4-terminal run, Docker Compose, E2E scripts, kill-and-resume drill |
| [Free Live Deployment Guide](docs/deployment.md) | Zero-cost live hosting on MongoDB Atlas M0 + Render Free + Streamlit Cloud |
| [Verification Report](docs/verification_report.md) | `pytest`, `smoke_test.py`, `e2e_scenarios.py`, `duplication_check.py`, base-project comparison |

## Quick Start

```powershell
# From repo root
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r relay/requirements.txt
Copy-Item relay\.env.example relay\.env

# Run linter & unit/integration tests (in-memory MongoDB)
cd relay
ruff check src tests
pytest -v

# Or launch the full stack with Docker Compose (MongoDB 7 + Mock World + API + Worker + UI)
docker compose up --build
```
