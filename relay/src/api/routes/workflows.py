"""Workflow CRUD, publish, manual trigger and NL compilation endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, status

from src.ai.compiler import compile_workflow
from src.api.deps import get_repos, require_auth
from src.api.schemas import (
    CompileRequest,
    TriggerRequest,
    WorkflowDetail,
    WorkflowSummary,
    workflow_detail,
    workflow_summary,
)
from src.db.repositories import Repositories
from src.services import run_service, workflow_service

router = APIRouter(prefix="/workflows", tags=["workflows"], dependencies=[Depends(require_auth)])


@router.get("", response_model=list[WorkflowSummary])
def list_workflows(repos: Repositories = Depends(get_repos)) -> list[WorkflowSummary]:
    return [workflow_summary(wf) for wf in repos.workflows.list()]


@router.post("/compile")
def compile_from_nl(payload: CompileRequest) -> dict[str, Any]:
    """Compile plain English into a validated draft definition, or a structured refusal."""
    return compile_workflow(payload.description)


@router.get("/{workflow_id}", response_model=WorkflowDetail)
def get_workflow(workflow_id: str, repos: Repositories = Depends(get_repos)) -> WorkflowDetail:
    return workflow_detail(workflow_service.get_workflow_or_404(repos, workflow_id))


@router.post("", response_model=WorkflowDetail, status_code=status.HTTP_201_CREATED)
def create_workflow(definition: dict[str, Any] = Body(...), repos: Repositories = Depends(get_repos)) -> WorkflowDetail:
    return workflow_detail(workflow_service.create_draft(repos, definition))


@router.put("/{workflow_id}", response_model=WorkflowDetail)
def update_workflow(
    workflow_id: str, definition: dict[str, Any] = Body(...), repos: Repositories = Depends(get_repos)
) -> WorkflowDetail:
    return workflow_detail(workflow_service.update_draft(repos, workflow_id, definition))


@router.post("/{workflow_id}/publish", response_model=WorkflowDetail)
def publish_workflow(workflow_id: str, repos: Repositories = Depends(get_repos)) -> WorkflowDetail:
    return workflow_detail(workflow_service.publish(repos, workflow_id))


@router.post("/{workflow_id}/trigger", status_code=status.HTTP_202_ACCEPTED)
def trigger_workflow(
    workflow_id: str,
    payload: TriggerRequest = Body(default_factory=TriggerRequest),
    repos: Repositories = Depends(get_repos),
) -> dict[str, Any]:
    return run_service.trigger_run(repos, workflow_id, "manual", payload.input)
