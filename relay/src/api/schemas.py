"""Pydantic request/response schemas and document -> response mappers."""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from src.db.mongo import as_utc

SECRET_MASK = "***redacted***"


# ---------------------------------------------------------------- requests
class TriggerRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


class CompileRequest(BaseModel):
    description: str = Field(..., min_length=5)


class ApprovalDecisionRequest(BaseModel):
    decided_by: str | None = None
    comment: str | None = None


# --------------------------------------------------------------- responses
class WorkflowSummary(BaseModel):
    id: str
    name: str
    description: str
    status: str
    trigger_type: str
    created_at: datetime
    updated_at: datetime


class WorkflowDetail(WorkflowSummary):
    definition: dict[str, Any]


class StepTrace(BaseModel):
    node_id: str
    type: str
    sequence: int
    status: str
    attempt: int
    input: Any = None
    output: Any = None
    error: str | None = None
    attempt_errors: list[str] = Field(default_factory=list)
    tokens_prompt: int | None = None
    tokens_completion: int | None = None
    idempotency_key: str | None = None
    approval_id: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None


class RunDetail(BaseModel):
    run_id: str
    id: str
    workflow_id: str
    status: str
    trigger_type: str
    input: dict[str, Any]
    current_node_id: str | None = None
    steps_executed: int
    ai_tokens_used: int
    error: str | None = None
    cancel_requested: bool = False
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    steps: list[StepTrace] = Field(default_factory=list)


class ApprovalOut(BaseModel):
    id: str
    run_id: str
    node_id: str
    message: str
    status: str
    decided_by: str | None = None
    decided_at: datetime | None = None
    created_at: datetime


# ------------------------------------------------------------------ mappers
def redact_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """Never expose webhook secrets through the API or console."""
    clean = copy.deepcopy(definition)
    trigger = clean.get("trigger")
    if isinstance(trigger, dict) and trigger.get("secret"):
        trigger["secret"] = SECRET_MASK
    return clean


def workflow_summary(doc: dict[str, Any]) -> WorkflowSummary:
    return WorkflowSummary(
        id=doc["_id"],
        name=doc.get("name", doc["_id"]),
        description=doc.get("description", ""),
        status=doc["status"],
        trigger_type=(doc["definition"].get("trigger") or {}).get("type", "manual"),
        created_at=as_utc(doc["created_at"]),
        updated_at=as_utc(doc["updated_at"]),
    )


def workflow_detail(doc: dict[str, Any]) -> WorkflowDetail:
    summary = workflow_summary(doc)
    return WorkflowDetail(**summary.model_dump(), definition=redact_definition(doc["definition"]))


def run_detail(doc: dict[str, Any], include_steps: bool = True) -> RunDetail:
    steps = []
    if include_steps:
        for s in doc.get("steps") or []:
            steps.append(
                StepTrace(
                    node_id=s["node_id"],
                    type=s["type"],
                    sequence=s["sequence"],
                    status=s["status"],
                    attempt=s.get("attempt") or 1,
                    input=s.get("input"),
                    output=s.get("output"),
                    error=s.get("error"),
                    attempt_errors=s.get("attempt_errors") or [],
                    tokens_prompt=s.get("tokens_prompt"),
                    tokens_completion=s.get("tokens_completion"),
                    idempotency_key=s.get("idempotency_key"),
                    approval_id=s.get("approval_id"),
                    started_at=as_utc(s.get("started_at")),
                    finished_at=as_utc(s.get("finished_at")),
                    duration_ms=s.get("duration_ms"),
                )
            )
    return RunDetail(
        run_id=doc["_id"],
        id=doc["_id"],
        workflow_id=doc["workflow_id"],
        status=doc["status"],
        trigger_type=doc["trigger_type"],
        input=doc.get("input") or {},
        current_node_id=doc.get("current_node_id"),
        steps_executed=doc.get("steps_executed", 0),
        ai_tokens_used=doc.get("ai_tokens_used", 0),
        error=doc.get("error"),
        cancel_requested=bool(doc.get("cancel_requested")),
        created_at=as_utc(doc["created_at"]),
        started_at=as_utc(doc.get("started_at")),
        finished_at=as_utc(doc.get("finished_at")),
        steps=steps,
    )


def approval_out(doc: dict[str, Any]) -> ApprovalOut:
    return ApprovalOut(
        id=doc["_id"],
        run_id=doc["run_id"],
        node_id=doc["node_id"],
        message=doc["message"],
        status=doc["status"],
        decided_by=doc.get("decided_by"),
        decided_at=as_utc(doc.get("decided_at")),
        created_at=as_utc(doc["created_at"]),
    )
