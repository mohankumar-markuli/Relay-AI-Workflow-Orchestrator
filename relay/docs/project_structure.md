# Project Structure

`relay-capstone-main/` at the repository root is kept **100% unmodified** as the original reference pack. The complete implementation lives inside `relay/`, which was copied from `relay-capstone-main/` and extended with `src/`, `tests/`, `tools/`, Docker, and documentation.

```text
Relay-AI-Workflow-Orchestrator/
├── .github/workflows/ci.yml        # GitHub Actions: validate_pack, ruff, pytest, live MongoDB smoke test, Docker build
├── render.yaml                     # Render Free Tier blueprint (relay-mock-world + relay-api)
├── relay-capstone-main/            # UNMODIFIED base capstone pack (reference only)
├── problem_statement.md            # Capstone problem statement
├── README.md                       # Root entry point linking into relay/
└── relay/                          # Production Relay application (built on copy of base pack)
    ├── data/                       # Canonical node_catalog.json, seed_workflows.json, payloads, nl_eval.jsonl
    ├── scripts/                    # Official mock_world.py, smoke_test.py, duplication_check.py, validate_pack.py
    ├── tools/
    │   ├── e2e_scenarios.py        # Live E2E test driver (AI triage, injections, chaos, step cap)
    │   └── run_e2e.ps1             # One-command Windows E2E + kill-and-resume runner
    ├── docs/
    │   ├── architecture.md         # MongoDB system design, state machine, crash recovery, SQL alternative
    │   ├── deployment.md           # Step-by-step zero-cost live deployment (Atlas + Render + Streamlit Cloud)
    │   ├── execution.md            # Local, Docker, and verification commands
    │   ├── installation.md         # Prerequisites and virtual environment setup
    │   ├── project_structure.md    # This file
    │   ├── setup.md                # .env reference and seed data
    │   ├── verification_report.md  # Full E2E outputs & comparison against relay-capstone-main
    │   ├── workflow.md             # Lifecycle, node types, triggers, approvals, guardrails
    │   └── (API_CONTRACT.md, DATA_MODEL.md, EVALUATION_GUIDE.md, IMPLEMENTATION_GUIDE.md)
    ├── src/
    │   ├── ai/
    │   │   ├── compiler.py         # Natural-language to workflow compiler + validation repair loop
    │   │   ├── eval_compiler.py    # Eval runner over data/nl_eval.jsonl
    │   │   └── provider.py         # AIProvider ABC, rate-limited OpenRouterProvider, MockAIProvider
    │   ├── api/
    │   │   ├── routes/             # Thin FastAPI routers: workflows, hooks, runs, approvals, health
    │   │   ├── app.py              # FastAPI factory, rate-limit middleware, lifespan
    │   │   ├── deps.py             # Bearer auth, rate limiter singleton, repo injection
    │   │   └── schemas.py          # Pydantic schemas + secret redaction mappers
    │   ├── core/
    │   │   ├── config.py           # Pydantic Settings (.env)
    │   │   ├── exceptions.py       # Domain exceptions -> HTTP status + error codes
    │   │   └── rate_limiter.py     # Thread-safe TokenBucketRateLimiter
    │   ├── db/
    │   │   ├── mongo.py            # MongoClient singleton, index creation, mongomock support
    │   │   ├── repositories.py     # Atomic MongoDB repositories (Workflow, Run, Approval, Queue, Schedule)
    │   │   └── seed.py             # Idempotent loader for data/seed_workflows.json
    │   ├── engine/
    │   │   ├── catalog.py          # Loader for data/node_catalog.json
    │   │   ├── nodes.py            # Node executors (http_request, condition, notify, order_action, ai)
    │   │   ├── orchestrator.py     # RunExecutor durable state machine & optimistic fencing
    │   │   ├── templates.py        # Strict {{trigger.body.*}} / {{nodes.*.output.*}} resolver
    │   │   └── validator.py        # Publish-time validator against catalog
    │   ├── services/
    │   │   ├── run_service.py      # Trigger, webhook verification, cancel, approval decisions
    │   │   └── workflow_service.py # Draft CRUD, secret preservation on edit, publish
    │   ├── ui/
    │   │   ├── requirements.txt    # Minimal deps for Streamlit Community Cloud
    │   │   └── streamlit_app.py    # Streamlit Operations Console
    │   ├── worker/
    │   │   └── runner.py           # Durable worker loop, lease reclamation, cron schedule ticker
    │   └── app.py                  # Re-exports FastAPI app
    ├── tests/                      # 26 unit & integration tests (pytest + mongomock)
    ├── .env.example
    ├── .gitignore
    ├── Dockerfile
    ├── docker-compose.yml
    ├── pyproject.toml
    ├── requirements.txt
    └── README.md
```
