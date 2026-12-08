"""Human approval gate listing, approve, and reject endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.deps import require_auth
from src.api.schemas import ApprovalDecisionRequest, ApprovalOut
from src.core.exceptions import ConflictError, NotFoundError
from src.db.database import get_db
from src.db.models import ApprovalModel, QueueJobModel, RunModel, StepModel

router = APIRouter(prefix="/approvals", tags=["approvals"])


def _to_out(apr: ApprovalModel) -> ApprovalOut:
    return ApprovalOut(
        id=apr.id,
        run_id=apr.run_id,
        node_id=apr.node_id,
        message=apr.message,
        status=apr.status,
        decided_by=apr.decided_by,
        decided_at=apr.decided_at,
        created_at=apr.created_at,
    )


@router.get("", response_model=list[ApprovalOut])
def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    _actor: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> list[ApprovalOut]:
    stmt = select(ApprovalModel).order_by(ApprovalModel.created_at.desc())
    if status_filter:
        stmt = stmt.where(ApprovalModel.status == status_filter)
    rows = db.scalars(stmt).all()
    return [_to_out(r) for r in rows]


@router.post("/{approval_id}/approve", response_model=ApprovalOut)
def approve(
    approval_id: str,
    body: ApprovalDecisionRequest = Body(default_factory=ApprovalDecisionRequest),
    actor: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> ApprovalOut:
    apr = db.get(ApprovalModel, approval_id)
    if apr is None:
        raise NotFoundError(f"Approval '{approval_id}' not found.", code="approval_not_found")
    if apr.status != "pending":
        raise ConflictError(
            f"Approval '{approval_id}' already has status '{apr.status}'.",
            code="approval_already_decided",
        )

    now = datetime.now(timezone.utc)
    decider = body.decided_by or actor
    apr.status = "approved"
    apr.decided_by = decider
    apr.decided_at = now

    run = db.get(RunModel, apr.run_id)
    if run is not None and run.status == "waiting_approval":
        # Complete the waiting approval step and advance to next node
        waiting_step = db.scalar(
            select(StepModel)
            .where(
                StepModel.run_id == run.run_id,
                StepModel.node_id == apr.node_id,
                StepModel.status == "waiting",
            )
            .order_by(StepModel.sequence.desc())
        )
        if waiting_step is not None:
            waiting_step.status = "succeeded"
            waiting_step.output = {"decision": "approved", "decided_by": decider, "approval_id": apr.id}
            waiting_step.finished_at = now
            started = waiting_step.started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            waiting_step.duration_ms = max(0, int((now - started).total_seconds() * 1000))

        nodes = {n["id"]: n for n in run.definition_snapshot.get("nodes", [])}
        node = nodes.get(apr.node_id, {})
        run.steps_executed += 1
        run.current_node_id = node.get("next")
        run.status = "queued"
        db.add(QueueJobModel(run_id=run.run_id, status="pending"))

    db.flush()
    db.refresh(apr)
    return _to_out(apr)


@router.post("/{approval_id}/reject", response_model=ApprovalOut)
def reject(
    approval_id: str,
    body: ApprovalDecisionRequest = Body(default_factory=ApprovalDecisionRequest),
    actor: str = Depends(require_auth),
    db: Session = Depends(get_db),
) -> ApprovalOut:
    apr = db.get(ApprovalModel, approval_id)
    if apr is None:
        raise NotFoundError(f"Approval '{approval_id}' not found.", code="approval_not_found")
    if apr.status != "pending":
        raise ConflictError(
            f"Approval '{approval_id}' already has status '{apr.status}'.",
            code="approval_already_decided",
        )

    now = datetime.now(timezone.utc)
    decider = body.decided_by or actor
    apr.status = "rejected"
    apr.decided_by = decider
    apr.decided_at = now

    run = db.get(RunModel, apr.run_id)
    if run is not None and run.status == "waiting_approval":
        waiting_step = db.scalar(
            select(StepModel)
            .where(
                StepModel.run_id == run.run_id,
                StepModel.node_id == apr.node_id,
                StepModel.status == "waiting",
            )
            .order_by(StepModel.sequence.desc())
        )
        if waiting_step is not None:
            waiting_step.status = "cancelled"
            waiting_step.output = {"decision": "rejected", "decided_by": decider, "approval_id": apr.id}
            waiting_step.finished_at = now

        run.status = "cancelled"
        run.error = f"Rejected at approval gate '{apr.node_id}' by {decider}"
        run.finished_at = now

    db.flush()
    db.refresh(apr)
    return _to_out(apr)
