# Project Structure

```text
Relay-AI-Workflow-Orchestrator/
├── .github/workflows/ci.yml      # GitHub Actions: Ruff lint, Pytest, Docker build
├── docs/                         # Architecture, setup, execution, and workflow docs
│   ├── architecture.md
│   ├── execution.md
│   ├── installation.md
│   ├── project_structure.md
│   ├── setup.md
│   └── workflow.md
├── relay-capstone-main/          # Unmodified base capstone pack (catalog, seeds, scripts)
├── src/
│   ├── ai/
│   │   ├── compiler.py           # Natural-language to workflow compiler + validation loop
│   │   ├── eval_compiler.py      # Evaluation runner over data/nl_eval.jsonl
│   │   └── provider.py           # OpenRouterProvider (rate-limited) & MockAIProvider
│   ├── api/
│   │   ├── routes/
│   │   │   ├── approvals.py      # GET /approvals, POST /approvals/{id}/approve|reject
│   │   │   ├── health.py         # GET /health, /catalog, /metrics
│   │   │   ├── hooks.py          # POST /hooks/{workflowId} (X-Relay-Secret)
│   │   │   ├── runs.py           # GET /runs, GET /runs/{id}, POST /runs/{id}/cancel
│   │   │   └── workflows.py      # Workflow CRUD, publish, trigger, compile
│   │   ├── app.py                # FastAPI factory, rate-limit middleware, lifespan
│   │   ├── deps.py               # Bearer token auth & rate-limiter singleton
│   │   └── schemas.py            # Pydantic request/response contracts
│   ├── core/
│   │   ├── config.py             # Pydantic Settings loaded from .env
│   │   ├── exceptions.py         # Structured domain exceptions & HTTP status codes
│   │   └── rate_limiter.py       # Thread-safe TokenBucketRateLimiter
│   ├── db/
│   │   ├── database.py           # SQLAlchemy engine (SQLite WAL / PostgreSQL) & sessions
│   │   ├── models.py             # ORM models: Workflow, Run, Step, Approval, QueueJob, Schedule
│   │   └── seed.py               # Idempotent loader for data/seed_workflows.json
│   ├── engine/
│   │   ├── catalog.py            # Loader for data/node_catalog.json
│   │   ├── nodes.py              # Node executors (http_request, condition, notify, order_action, ai)
│   │   ├── orchestrator.py       # Durable run loop, persist-then-advance, caps, approval gate
│   │   ├── templates.py          # Strict {{trigger.body.*}} / {{nodes.*.output.*}} resolver
│   │   └── validator.py          # Publish-time definition validator against catalog
│   ├── ui/
│   │   └── streamlit_app.py      # Streamlit Operations Console
│   ├── worker/
│   │   └── runner.py             # Durable worker loop, lease reclamation, cron ticker
│   └── app.py                    # Re-exports FastAPI app for uvicorn src.app:app
├── tests/                        # Unit & integration test suite
├── .env.example                  # Sample environment variables
├── .gitignore                    # Excludes .env, .venv, *.db, caches
├── Dockerfile                    # Multi-service container image
├── docker-compose.yml            # Orchestrates mock-world, api, worker, and ui
├── pyproject.toml                # Ruff & Pytest configuration
├── requirements.txt              # Pinned minimum Python dependencies
└── README.md                     # Project entry point
```
