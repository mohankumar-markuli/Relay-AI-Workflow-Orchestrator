"""Workflow lifecycle use cases: create, update, publish (draft -> published)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from croniter import croniter

from src.api.schemas import SECRET_MASK
from src.core.exceptions import NotFoundError, ValidationError
from src.db.mongo import utcnow
from src.db.repositories import Repositories
from src.engine.validator import validate_workflow_definition


def get_workflow_or_404(repos: Repositories, workflow_id: str) -> dict[str, Any]:
    wf = repos.workflows.get(workflow_id)
    if wf is None:
        raise NotFoundError(f"Workflow '{workflow_id}' not found.", code="workflow_not_found")
    return wf


def create_draft(repos: Repositories, definition: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(definition, dict) or not definition.get("id"):
        raise ValidationError("Workflow definition must include a non-empty 'id'.", code="missing_workflow_id")
    return repos.workflows.insert(definition, status="draft")


def update_draft(repos: Repositories, workflow_id: str, definition: dict[str, Any]) -> dict[str, Any]:
    existing = get_workflow_or_404(repos, workflow_id)
    definition = dict(definition)
    definition["id"] = workflow_id
    # A client that round-trips the redacted definition must not wipe the real secret.
    trigger = definition.get("trigger")
    if isinstance(trigger, dict) and trigger.get("secret") == SECRET_MASK:
        trigger = dict(trigger)
        trigger["secret"] = (existing["definition"].get("trigger") or {}).get("secret")
        definition["trigger"] = trigger
    updated = repos.workflows.update_definition(workflow_id, definition)
    assert updated is not None
    return updated


def publish(repos: Repositories, workflow_id: str) -> dict[str, Any]:
    wf = get_workflow_or_404(repos, workflow_id)
    validate_workflow_definition(wf["definition"])  # raises 422 with a distinct code per case
    published = repos.workflows.set_status(workflow_id, "published")
    assert published is not None

    trigger = wf["definition"].get("trigger") or {}
    if trigger.get("type") == "schedule" and trigger.get("cron"):
        next_fire = croniter(trigger["cron"], utcnow()).get_next(datetime)
        repos.schedules.upsert_for_workflow(workflow_id, trigger["cron"], next_fire)
    return published
