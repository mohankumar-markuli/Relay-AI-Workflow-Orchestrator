"""Webhook trigger endpoint, protected only by the per-workflow X-Relay-Secret."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Header, status

from src.api.deps import get_repos
from src.db.repositories import Repositories
from src.services import run_service

router = APIRouter(prefix="/hooks", tags=["webhooks"])


@router.post("/{workflow_id}", status_code=status.HTTP_202_ACCEPTED)
def trigger_webhook(
    workflow_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    x_relay_secret: str | None = Header(default=None, alias="X-Relay-Secret"),
    repos: Repositories = Depends(get_repos),
) -> dict[str, Any]:
    return run_service.trigger_webhook(repos, workflow_id, x_relay_secret, body)
