"""Workflow CRUD, publish validation, manual trigger, and NL compilation endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from croniter import croniter
from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.ai.compiler import compile_workflow
from src.api.deps import require_auth
from src.api.schemas import CompileRequest, TriggerRequest, WorkflowDetail, WorkflowSummary
from src.core.exceptions import ConflictError, NotFoundError, ValidationError
from src.db.database import get_db
from src.db.models import QueueJobModel, RunModel, ScheduleModel, WorkflowModel
from src.engine.validator import validate_workflow_definition

router = APIRouter(prefix="/workflows", tags=["workflows"], dependencies=[Depends(require_auth)])


def _to_summary(wf: WorkflowModel) -> WorkflowSummary:
    return WorkflowSummary(
        id=wf.id,
        name=wf.name,
        description=wf.description,
        status=wf.status,
        trigger_type=(wf.definition.get("trigger") or {}).get("type", "manual"),
        created_at=wf.created_at,
        updated_at=wf.updated_at,
    )


def _to_detail(wf: WorkflowModel) -> WorkflowDetail:
    return WorkflowDetail(
        id=wf.id,
        name=wf.name,
        description=wf.description,
        status=wf.status,
        trigger_type=(wf.definition.get("trigger") or {}).get("type", "manual"),
        created_at=wf.created_at,
        updated_at=wf.updated_at,
        definition=wf.definition,
    )


@router.get("", response_model=list[WorkflowSummary])
def list_workflows(db: Session = Depends(get_db)) -> list[WorkflowSummary]:
    workflows = db.scalars(select(WorkflowModel).order_by(WorkflowModel.created_at.desc())).all()
    return [_to_summary(wf) for wf in workflows]


@router.get("/{workflow_id}", response_model=WorkflowDetail)
def get_workflow(workflow_id: str, db: Session = Depends(get_db)) -> WorkflowDetail:
    wf = db.get(WorkflowModel, workflow_id)
    if wf is None:
        raise NotFoundError(f"Workflow '{workflow_id}' not found.", code="workflow_not_found")
    return _to_detail(wf)


@router.post("", response_model=WorkflowDetail, status_code=status.HTTP_201_CREATED)
def create_workflow(
    definition: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> WorkflowDetail:
    if not isinstance(definition, dict) or not definition.get("id"):
        raise ValidationError("Workflow definition must include a non-empty 'id'.", code="missing_workflow_id")

    wf_id = str(definition["id"])
    if db.get(WorkflowModel, wf_id) is not None:
        raise ConflictError(f"Workflow '{wf_id}' already exists.", code="workflow_exists")

    wf = WorkflowModel(
        id=wf_id,
        name=str(definition.get("name") or wf_id),
        description=str(definition.get("description") or ""),
        status="draft",
        definition=definition,
    )
    db.add(wf)
    db.flush()
    db.refresh(wf)
    return _to_detail(wf)


@router.put("/{workflow_id}", response_model=WorkflowDetail)
def update_workflow(
    workflow_id: str,
    definition: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
) -> WorkflowDetail:
    wf = db.get(WorkflowModel, workflow_id)
    if wf is None:
        raise NotFoundError(f"Workflow '{workflow_id}' not found.", code="workflow_not_found")

    definition = dict(definition)
    definition["id"] = workflow_id
    wf.name = str(definition.get("name") or wf.name)
    wf.description = str(definition.get("description") or "")
    wf.definition = definition
    wf.status = "draft"
    db.flush()
    db.refresh(wf)
    return _to_detail(wf)


@router.post("/{workflow_id}/publish", response_model=WorkflowDetail)
def publish_workflow(workflow_id: str, db: Session = Depends(get_db)) -> WorkflowDetail:
    wf = db.get(WorkflowModel, workflow_id)
    if wf is None:
        raise NotFoundError(f"Workflow '{workflow_id}' not found.", code="workflow_not_found")

    validate_workflow_definition(wf.definition)
    wf.status = "published"

    trigger = wf.definition.get("trigger") or {}
    if trigger.get("type") == "schedule" and trigger.get("cron"):
        now = datetime.now(timezone.utc)
        next_fire = croniter(trigger["cron"], now).get_next(datetime)
        sched = db.scalar(select(ScheduleModel).where(ScheduleModel.workflow_id == wf.id))
        if sched is None:
            db.add(
                ScheduleModel(
                    id=f"sch_{wf.id}",
                    workflow_id=wf.id,
                    cron=trigger["cron"],
                    next_fire_at=next_fire,
                    enabled=True,
                )
            )
        else:
            sched.cron = trigger["cron"]
            sched.next_fire_at = next_fire
            sched.enabled = True

    db.flush()
    db.refresh(wf)
    return _to_detail(wf)


@router.post("/{workflow_id}/trigger", status_code=status.HTTP_202_ACCEPTED)
def trigger_workflow(
    workflow_id: str,
    payload: TriggerRequest = Body(default_factory=TriggerRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    wf = db.get(WorkflowModel, workflow_id)
    if wf is None:
        raise NotFoundError(f"Workflow '{workflow_id}' not found.", code="workflow_not_found")
    if wf.status != "published":
        raise ConflictError(
            f"Workflow '{workflow_id}' is '{wf.status}'; publish it before triggering.",
            code="workflow_not_published",
        )

    run_id = f"run_{uuid.uuid4().hex[:12]}"
    run = RunModel(
        run_id=run_id,
        workflow_id=wf.id,
        definition_snapshot=wf.definition,
        status="queued",
        trigger_type="manual",
        input_data=payload.input,
        current_node_id=wf.definition.get("entry"),
    )
    db.add(run)
    db.flush()
    db.add(QueueJobModel(run_id=run_id, status="pending"))
    db.flush()
    return {"run_id": run_id, "status": "queued", "workflow_id": wf.id}


@router.post("/compile")
def compile_from_nl(payload: CompileRequest) -> dict[str, Any]:
    """Compile a plain-English description into a Relay workflow draft or refusal."""
    return compile_workflow(payload.description)
