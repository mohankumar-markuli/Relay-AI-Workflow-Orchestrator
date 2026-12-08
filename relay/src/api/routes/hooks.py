"""Webhook trigger endpoint protected by per-workflow X-Relay-Secret."""

from __future__ import annotations

import hmac
import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, status
from sqlalchemy.orm import Session

from src.core.exceptions import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError
from src.db.database import get_db
from src.db.models import QueueJobModel, RunModel, WorkflowModel

router = APIRouter(prefix="/hooks", tags=["webhooks"])


@router.post("/{workflow_id}", status_code=status.HTTP_202_ACCEPTED)
def trigger_webhook(
    workflow_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    x_relay_secret: str | None = Header(default=None, alias="X-Relay-Secret"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    wf = db.get(WorkflowModel, workflow_id)
    if wf is None:
        raise NotFoundError(f"Workflow '{workflow_id}' not found.", code="workflow_not_found")
    if wf.status != "published":
        raise ConflictError(
            f"Workflow '{workflow_id}' is not published.",
            code="workflow_not_published",
        )

    trigger = wf.definition.get("trigger") or {}
    if trigger.get("type") != "webhook":
        raise ConflictError(
            f"Workflow '{workflow_id}' does not use a webhook trigger.",
            code="invalid_trigger_type",
        )

    expected_secret = str(trigger.get("secret") or "")
    if not x_relay_secret:
        raise UnauthorizedError("Missing X-Relay-Secret header.", code="missing_webhook_secret")
    if not hmac.compare_digest(x_relay_secret, expected_secret):
        raise ForbiddenError("Invalid X-Relay-Secret header.", code="invalid_webhook_secret")

    run_id = f"run_{uuid.uuid4().hex[:12]}"
    run = RunModel(
        run_id=run_id,
        workflow_id=wf.id,
        definition_snapshot=wf.definition,
        status="queued",
        trigger_type="webhook",
        input_data=body,
        current_node_id=wf.definition.get("entry"),
    )
    db.add(run)
    db.flush()
    db.add(QueueJobModel(run_id=run_id, status="pending"))
    db.flush()
    return {"run_id": run_id, "status": "queued", "workflow_id": wf.id}
