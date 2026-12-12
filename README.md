# Relay — AI Workflow Orchestrator (Capstone Project)

A production-grade, durable **AI-first workflow orchestration platform** built with **Python**, **FastAPI**, **MongoDB**, **OpenRouter**, and **Streamlit**.

---

## Live Deployment

| Service | Live URL | Description |
|---|---|---|
| **Streamlit Operations Console (UI)** | `https://<your-streamlit-app>.streamlit.app` *(update after Streamlit Cloud deploy)* | Interactive console for workflows, run traces, approvals, NL compiler, and chaos testing |
| **Relay FastAPI Backend** | https://relay-api-i4t9.onrender.com | REST API + embedded durable worker backed by MongoDB Atlas M0 |
| **Interactive API Docs (Swagger)** | https://relay-api-i4t9.onrender.com/docs | OpenAPI explorer for all endpoints |
| **Health & DB Readiness** | https://relay-api-i4t9.onrender.com/ready | Live MongoDB Atlas connectivity check |
| **Mock External World** | https://relay-mock-world-i4t9.onrender.com/health | Idempotency-aware external world (email, chat, orders, refunds, shipments, ledger) |

> **Note:** Free-tier Render services sleep after 15 minutes of inactivity and wake in ~30–50 seconds on the first request.

---

## Key Capabilities

- **Draft -> Publish Lifecycle & Immutable Snapshots**: Catalog-validated publishing (`relay/data/node_catalog.json`) and per-run `definition_snapshot` isolation.
- **MongoDB Durability & Exactly-Once Side Effects**: Single-document atomic `runs` + embedded `steps[]`, optimistic lease fencing (`steps_executed == n`), `findOneAndUpdate` queue leasing, expired-lease reclamation, and stable `{run_id}:{node_id}:{sequence}` `Idempotency-Key` headers.
- **Deterministic & AI Nodes**: `http_request`, `condition`, non-blocking durable `delay`, `notify`, `approval`, engine-gated `order_action`, and `ai` (OpenRouter adapter with `jsonschema` validation, 1-shot repair retry, and token tracking).
- **Guardrails & Rate Limiting**: Prompt-injection-resistant approval gates, `max_steps` / `timeout_seconds` / `max_ai_tokens` caps, webhook secret redaction, and Token Bucket rate limiting (`429` + `X-RateLimit-*` headers).
- **Good-To-Have Extras Included**: Natural-language workflow compiler (`POST /workflows/compile`) and cron `schedule` triggers.

---

## Run with Docker (One Command)

```bash
cd relay
cp .env.example .env   # add OPENROUTER_API_KEY (or set AI_PROVIDER_MODE=mock)
docker compose up --build
```

Services exposed locally:
- **Streamlit Console**: `http://localhost:8501`
- **Relay API + Swagger**: `http://localhost:8080/docs`
- **Mock World**: `http://localhost:9210/admin/ledger`
- **MongoDB 7**: `localhost:27017`

---

## Repository Layout

- **[`relay/`](relay/)** — Complete Relay application (`data/`, `scripts/`, `src/`, `tests/`, `tools/`, `docs/`, `Dockerfile`, `docker-compose.yml`).
- **[`render.yaml`](render.yaml)** — Zero-cost Render Blueprint for deploying `relay-mock-world` and `relay-api`.
- **[`.github/workflows/ci.yml`](.github/workflows/ci.yml)** — GitHub Actions CI running pack validation, Ruff linting, Pytest (26 tests), live MongoDB smoke test (28 checks), and Docker build.

## Documentation

1. **[Project Overview](relay/README.md)** — Features, quick start, and architecture summary
2. **[Installation Guide](relay/docs/installation.md)** — Python `.venv`, MongoDB options, dependencies
3. **[Environment Setup](relay/docs/setup.md)** — `.env` variables, OpenRouter key, seed workflows
4. **[Architecture & System Design](relay/docs/architecture.md)** — Diagrams, MongoDB schema, state machine, crash recovery, SQL alternative
5. **[Workflows & Guardrails](relay/docs/workflow.md)** — Lifecycle, node types, approvals, caps, secret hygiene
6. **[Execution & Demo Guide](relay/docs/execution.md)** — Local 4-terminal run, Docker Compose, E2E scripts, kill-and-resume drill
7. **[Free Live Deployment Guide](relay/docs/deployment.md)** — MongoDB Atlas M0 + Render Free + Streamlit Community Cloud
8. **[Verification Report](relay/docs/verification_report.md)** — `pytest` (26/26), `smoke_test.py` (28/28), `e2e_scenarios.py` (17/17), and `duplication_check.py` (PASS)
