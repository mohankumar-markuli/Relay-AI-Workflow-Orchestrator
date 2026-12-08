"""Run listing, trace inspection, and cancellation endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.deps import require_auth
from src.api.schemas import RunDetail, StepTrace
from src.core.exceptions import ConflictError, NotFoundError
from src.db.database import get_db
from src.db.models import QueueJobModel, RunModel

router = APIRouter(prefix="/runs", tags=["runs"], dependencies=[Depends(require_auth)])

TERMINAL_STATUSES = {"succeeded", "failed", "cancelled"}


def _to_run_detail(run: RunModel, include_steps: bool = True) -> RunDetail:
    steps_out: list[StepTrace] = []
    if include_steps:
        for s in sorted(run.steps, key=lambda x: x.sequence):
            steps_out.append(
                StepTrace(
                    node_id=s.node_id,
                    type=s.node_type,
                    sequence=s.sequence,
                    status=s.status,
                    attempt=s.attempt,
                    input=s.resolved_input,
                    output=s.output,
                    error=s.error,
                    tokens_prompt=s.tokens_prompt,
                    tokens_completion=s.tokens_completion,
                    idempotency_key=s.idempotency_key,
                    started_at=s.started_at,
                    duration_ms=s.duration_ms,
                )
            )
    return RunDetail(
        run_id=run.run_id,
        workflow_id=run.workflow_id,
        status=run.status,
        trigger_type=run.trigger_type,
        input=run.input_data or {},
        current_node_id=run.current_node_id,
        steps_executed=run.steps_executed,
        ai_tokens_used=run.ai_tokens_used,
        error=run.error,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
        steps=steps_out,
    )


@router.get("", response_model=list[RunDetail])
def list_runs(
    workflow_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[RunDetail]:
    stmt = select(RunModel).order_by(RunModel.created_at.desc()).limit(limit)
    if workflow_id:
        stmt = stmt.where(RunModel.workflow_id == workflow_id)
    if status_filter:
        stmt = stmt.where(RunModel.status == status_filter)
    runs = db.scalars(stmt).all()
    return [_to_run_detail(r, include_steps=False) for r in runs]


@router.get("/{run_id}", response_model=RunDetail)
def get_run(run_id: str, db: Session = Depends(get_db)) -> RunDetail:
    run = db.get(RunModel, run_id)
    if run is None:
        raise NotFoundError(f"Run '{run_id}' not found.", code="run_not_found")
    return _to_run_detail(run, include_steps=True)


@router.post("/{run_id}/cancel", response_model=RunDetail)
def cancel_run(run_id: str, db: Session = Depends(get_db)) -> RunDetail:
    run = db.get(RunModel, run_id)
    if run is None:
        raise NotFoundError(f"Run '{run_id}' not found.", code="run_not_found")
    if run.status in TERMINAL_STATUSES:
        raise ConflictError(
            f"Run '{run_id}' is already in terminal status '{run.status}'.",
            code="run_already_terminal",
        )

    now = datetime.now(timezone.utc)
    run.cancel_requested = True

    if run.status in ("queued", "waiting_approval"):
        run.status = "cancelled"
        run.error = "Cancelled by user"
        run.finished_at = now

        # Close any pending approvals
        for apr in run.approvals:
            if apr.status == "pending":
                apr.status = "cancelled"
                apr.decided_by = "system:cancel"
                apr.decided_at = now

        # Close any waiting steps
        for step in run.steps:
            if step.status == "waiting":
                step.status = "cancelled"
                step.finished_at = now

        # Mark pending queue jobs done
        jobs = db.scalars(
            select(QueueJobModel).where(
                QueueJobModel.run_id == run_id,
                QueueJobModel.status == "pending",
            )
        ).all()
        for job in jobs:
            job.status = "done"

    db.flush()
    db.refresh(run)
    return _to_run_detail(run, include_steps=True)
