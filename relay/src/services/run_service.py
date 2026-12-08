"""Run use cases: trigger (manual/webhook), cancel, and approval decisions."""

from __future__ import annotations

import hmac
import uuid
from typing import Any

from src.core.exceptions import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError
from src.db.repositories import TERMINAL_STATUSES, Repositories
from src.services.workflow_service import get_workflow_or_404


def new_run_id() -> str:
    return f"run_{uuid.uuid4().hex[:12]}"


def trigger_run(repos: Repositories, workflow_id: str, trigger_type: str, input_data: dict[str, Any]) -> dict[str, Any]:
    """Snapshot the published definition onto a new run and enqueue it. Never executes inline."""
    wf = get_workflow_or_404(repos, workflow_id)
    if wf["status"] != "published":
        raise ConflictError(
            f"Workflow '{workflow_id}' is '{wf['status']}'; publish it before triggering.",
            code="workflow_not_published",
        )
    run_id = new_run_id()
    repos.runs.create(run_id, wf, trigger_type, input_data)
    repos.queue.enqueue(run_id)
    return {"run_id": run_id, "id": run_id, "status": "queued", "workflow_id": workflow_id}


def trigger_webhook(
    repos: Repositories, workflow_id: str, provided_secret: str | None, body: dict[str, Any]
) -> dict[str, Any]:
    wf = get_workflow_or_404(repos, workflow_id)
    trigger = wf["definition"].get("trigger") or {}
    if trigger.get("type") != "webhook":
        raise ConflictError(f"Workflow '{workflow_id}' does not use a webhook trigger.", code="invalid_trigger_type")
    if not provided_secret:
        raise UnauthorizedError("Missing X-Relay-Secret header.", code="missing_webhook_secret")
    if not hmac.compare_digest(provided_secret.encode(), str(trigger.get("secret") or "").encode()):
        raise ForbiddenError("Invalid X-Relay-Secret header.", code="invalid_webhook_secret")
    return trigger_run(repos, workflow_id, "webhook", body)


def get_run_or_404(repos: Repositories, run_id: str) -> dict[str, Any]:
    run = repos.runs.get(run_id)
    if run is None:
        raise NotFoundError(f"Run '{run_id}' not found.", code="run_not_found")
    return run


def cancel_run(repos: Repositories, run_id: str) -> dict[str, Any]:
    run = get_run_or_404(repos, run_id)
    if run["status"] in TERMINAL_STATUSES:
        raise ConflictError(
            f"Run '{run_id}' is already in terminal status '{run['status']}'.", code="run_already_terminal"
        )

    repos.runs.request_cancel(run_id)
    if run["status"] in ("queued", "waiting_approval"):
        # Nothing is executing: finish immediately (conditional on the status we saw).
        if repos.runs.finish(run_id, "cancelled", error="Cancelled by user", from_statuses=[run["status"]]):
            repos.runs.close_waiting_steps(run)
            repos.approvals.close_pending_for_run(run_id)
            repos.queue.complete_if_pending(run_id)
            return get_run_or_404(repos, run_id)

    # Running (or raced into running): the engine stops cooperatively between steps.
    repos.queue.wake(run_id)
    return get_run_or_404(repos, run_id)


def decide_approval(repos: Repositories, approval_id: str, decision: str, decided_by: str) -> dict[str, Any]:
    """Record a human decision. Approve re-enqueues the run; reject cancels it."""
    existing = repos.approvals.get(approval_id)
    if existing is None:
        raise NotFoundError(f"Approval '{approval_id}' not found.", code="approval_not_found")
    decided = repos.approvals.decide(approval_id, decision, decided_by)
    if decided is None:
        current = repos.approvals.get(approval_id) or existing
        raise ConflictError(
            f"Approval '{approval_id}' already has status '{current['status']}'.", code="approval_already_decided"
        )

    run_id = decided["run_id"]
    if decision == "approved":
        repos.queue.enqueue(run_id)  # the worker completes the approval step and continues
    else:
        run = repos.runs.get(run_id)
        if run is not None and run["status"] == "waiting_approval":
            seq_index = int(decided["sequence"]) - 1
            from src.db.mongo import utcnow

            repos.runs.finish(
                run_id,
                "cancelled",
                error=f"Rejected at approval gate '{decided['node_id']}' by {decided_by}",
                step_index=seq_index,
                step_fields={
                    "status": "cancelled",
                    "output": {"decision": "rejected", "decided_by": decided_by, "approval_id": approval_id},
                    "finished_at": utcnow(),
                },
                from_statuses=["waiting_approval"],
            )
    return decided
