"""FastAPI application factory with rate limiting, exception handlers, and lifespan."""

from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from src.api.deps import get_api_rate_limiter
from src.api.routes import approvals, health, hooks, runs, workflows
from src.core.config import get_settings
from src.core.exceptions import RelayError
from src.db.mongo import get_db
from src.db.repositories import Repositories
from src.db.seed import seed_workflows
from src.worker.runner import run_worker_loop


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    get_db()  # connect lazily + ensure indexes
    seed_workflows(Repositories())

    stop_event: threading.Event | None = None
    worker_thread: threading.Thread | None = None
    if settings.worker_embedded:
        stop_event = threading.Event()
        worker_thread = threading.Thread(
            target=run_worker_loop,
            kwargs={"stop_event": stop_event},
            daemon=True,
            name="relay-embedded-worker",
        )
        worker_thread.start()

    try:
        yield
    finally:
        if stop_event is not None:
            stop_event.set()
        if worker_thread is not None:
            worker_thread.join(timeout=3.0)


def create_app() -> FastAPI:
    """Construct and configure the Relay FastAPI application."""
    app = FastAPI(
        title="Relay AI Workflow Orchestrator",
        version="1.0.0",
        description="Durable AI-first workflow orchestration engine with human approval gates and rate limiting.",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def rate_limit_middleware(request: Request, call_next: Any):
        # Exempt /health from rate limiting
        if request.url.path == "/health":
            return await call_next(request)

        client_key = request.client.host if request.client else "anonymous"
        limiter = get_api_rate_limiter()
        decision = limiter.check(key=client_key)
        if not decision.allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "message": "Rate limit exceeded. Please retry later.",
                        "code": "rate_limit_exceeded",
                    }
                },
                headers={
                    "X-RateLimit-Limit": str(decision.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(decision.reset_after_seconds),
                    "Retry-After": str(max(1, int(decision.reset_after_seconds))),
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(decision.limit)
        response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
        response.headers["X-RateLimit-Reset"] = str(decision.reset_after_seconds)
        return response

    @app.exception_handler(RelayError)
    async def relay_error_handler(_request: Request, exc: RelayError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"message": exc.message, "code": exc.code, "details": exc.details}},
        )

    app.include_router(health.router)
    app.include_router(workflows.router)
    app.include_router(hooks.router)
    app.include_router(runs.router)
    app.include_router(approvals.router)

    return app


app = create_app()
