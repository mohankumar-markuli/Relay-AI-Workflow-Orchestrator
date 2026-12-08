"""Health, catalog, and system metrics endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.core.config import get_settings
from src.db.database import get_db
from src.db.models import ApprovalModel, QueueJobModel, RunModel, WorkflowModel
from src.engine.catalog import load_catalog

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict[str, Any]:
    settings = get_settings()
    return {
        "status": "ok",
        "environment": settings.relay_env,
        "ai_provider_mode": settings.ai_provider_mode,
        "rate_limit_rpm": settings.rate_limit_requests_per_minute,
    }


@router.get("/catalog")
def get_catalog() -> dict[str, Any]:
    return load_catalog()


@router.get("/metrics")
def metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    workflows_total = db.scalar(select(func.count()).select_from(WorkflowModel)) or 0
    runs_by_status = dict(
        db.execute(select(RunModel.status, func.count()).group_by(RunModel.status)).all()
    )
    pending_approvals = (
        db.scalar(
            select(func.count()).select_from(ApprovalModel).where(ApprovalModel.status == "pending")
        )
        or 0
    )
    pending_jobs = (
        db.scalar(
            select(func.count()).select_from(QueueJobModel).where(QueueJobModel.status == "pending")
        )
        or 0
    )
    return {
        "workflows_total": workflows_total,
        "runs_by_status": runs_by_status,
        "pending_approvals": pending_approvals,
        "pending_queue_jobs": pending_jobs,
    }
