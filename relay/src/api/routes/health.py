"""Health, readiness, catalog and metrics endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from src.api.deps import get_repos
from src.core.config import get_settings
from src.db.mongo import ping
from src.db.repositories import Repositories
from src.engine.catalog import load_catalog

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, Any]:
    """Liveness probe (no dependencies), used by Render/Docker health checks."""
    settings = get_settings()
    return {
        "status": "ok",
        "environment": settings.relay_env,
        "ai_provider_mode": settings.ai_provider_mode,
        "embedded_worker": settings.worker_embedded,
        "rate_limit_rpm": settings.rate_limit_requests_per_minute,
    }


@router.get("/ready")
def ready() -> JSONResponse:
    """Readiness probe: verifies MongoDB connectivity."""
    ok = ping()
    return JSONResponse(status_code=200 if ok else 503, content={"database": "ok" if ok else "unreachable"})


@router.get("/catalog")
def get_catalog() -> dict[str, Any]:
    return load_catalog()


@router.get("/metrics")
def metrics(repos: Repositories = Depends(get_repos)) -> dict[str, Any]:
    return {
        "workflows_total": repos.workflows.count(),
        "runs_by_status": repos.runs.count_by_status(),
        "pending_approvals": repos.approvals.count_pending(),
        "pending_queue_jobs": repos.queue.count_pending(),
    }
