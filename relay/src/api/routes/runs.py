"""Run listing, trace inspection and cancellation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from src.api.deps import get_repos, require_auth
from src.api.schemas import RunDetail, run_detail
from src.db.repositories import Repositories
from src.services import run_service

router = APIRouter(prefix="/runs", tags=["runs"], dependencies=[Depends(require_auth)])


@router.get("", response_model=list[RunDetail])
def list_runs(
    workflow_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    repos: Repositories = Depends(get_repos),
) -> list[RunDetail]:
    return [run_detail(r, include_steps=False) for r in repos.runs.list(workflow_id, status_filter, limit)]


@router.get("/{run_id}", response_model=RunDetail)
def get_run(run_id: str, repos: Repositories = Depends(get_repos)) -> RunDetail:
    return run_detail(run_service.get_run_or_404(repos, run_id))


@router.post("/{run_id}/cancel", response_model=RunDetail)
def cancel_run(run_id: str, repos: Repositories = Depends(get_repos)) -> RunDetail:
    return run_detail(run_service.cancel_run(repos, run_id))
