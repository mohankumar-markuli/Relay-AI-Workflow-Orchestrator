"""Human approval endpoints: list, approve (resume) and reject (cancel)."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query

from src.api.deps import get_repos, require_auth
from src.api.schemas import ApprovalDecisionRequest, ApprovalOut, approval_out
from src.db.repositories import Repositories
from src.services import run_service

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalOut])
def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    _actor: str = Depends(require_auth),
    repos: Repositories = Depends(get_repos),
) -> list[ApprovalOut]:
    return [approval_out(a) for a in repos.approvals.list(status_filter)]


@router.post("/{approval_id}/approve", response_model=ApprovalOut)
def approve(
    approval_id: str,
    body: ApprovalDecisionRequest = Body(default_factory=ApprovalDecisionRequest),
    actor: str = Depends(require_auth),
    repos: Repositories = Depends(get_repos),
) -> ApprovalOut:
    return approval_out(run_service.decide_approval(repos, approval_id, "approved", body.decided_by or actor))


@router.post("/{approval_id}/reject", response_model=ApprovalOut)
def reject(
    approval_id: str,
    body: ApprovalDecisionRequest = Body(default_factory=ApprovalDecisionRequest),
    actor: str = Depends(require_auth),
    repos: Repositories = Depends(get_repos),
) -> ApprovalOut:
    return approval_out(run_service.decide_approval(repos, approval_id, "rejected", body.decided_by or actor))
