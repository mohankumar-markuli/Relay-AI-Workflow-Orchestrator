# Relay — AI Workflow Orchestrator (Capstone Project)

This repository contains the complete, production-ready implementation of **Relay**, an AI-first durable workflow orchestration platform built with **Python**, **FastAPI**, **MongoDB**, **OpenRouter**, and **Streamlit**.

## Repository Layout

- **[`relay/`](relay/)** — The complete Relay application, built on a copy of the base capstone pack (`data/`, `scripts/`, `src/`, `tests/`, `tools/`, `docs/`, `Dockerfile`, `docker-compose.yml`).
- **[`relay-capstone-main/`](relay-capstone-main/)** — The original base capstone repository, kept **100% unmodified** for reference.
- **[`render.yaml`](render.yaml)** — Zero-cost Render Blueprint for deploying `relay-mock-world` and `relay-api` live.
- **[`.github/workflows/ci.yml`](.github/workflows/ci.yml)** — GitHub Actions CI running pack validation, Ruff linting, Pytest, live MongoDB smoke test, and Docker build.

## Start Here

1. **Read the project overview**: [relay/README.md](relay/README.md)
2. **Set up locally**: [relay/docs/installation.md](relay/docs/installation.md) & [relay/docs/setup.md](relay/docs/setup.md)
3. **Architecture & MongoDB design**: [relay/docs/architecture.md](relay/docs/architecture.md)
4. **Run locally & verify**: [relay/docs/execution.md](relay/docs/execution.md)
5. **Deploy live for free (Atlas + Render + Streamlit Cloud)**: [relay/docs/deployment.md](relay/docs/deployment.md)
6. **Verification & base-project comparison**: [relay/docs/verification_report.md](relay/docs/verification_report.md)
