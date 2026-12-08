"""Integration tests for API, durable queue, worker, approvals, snapshots, caps, and crash recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from src.core.exceptions import TransientStepError
from src.db.database import db_session
from src.db.models import QueueJobModel
from src.worker.runner import run_once


def test_webhook_secret_and_approval_lifecycle(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded_calls: list[tuple[str, str, str | None]] = []

    def fake_req(method: str, url: str, headers=None, **kwargs):
        recorded_calls.append((method, url, (headers or {}).get("Idempotency-Key")))
        return 200, {"delivered": True, "notification_id": "ntf_1"}

    monkeypatch.setattr("src.engine.nodes._request_with_timeout", fake_req)

    # Wrong secret -> 403
    bad = client.post(
        "/hooks/wf_expense_approval",
        json={"employee_email": "a@example.com", "amount_usd": 40, "description": "Lunch"},
        headers={"X-Relay-Secret": "wrong"},
    )
    assert bad.status_code in (401, 403)

    # Small expense -> auto-approved
    ok_small = client.post(
        "/hooks/wf_expense_approval",
        json={"employee_email": "a@example.com", "amount_usd": 40, "description": "Lunch"},
        headers={"X-Relay-Secret": "whsec_expense_774"},
    )
    assert ok_small.status_code == 202
    small_run = ok_small.json()["run_id"]
    assert run_once() is True
    assert client.get(f"/runs/{small_run}", headers=auth_headers).json()["status"] == "succeeded"

    # Large expense -> pauses in waiting_approval, then approve -> succeeded
    ok_large = client.post(
        "/hooks/wf_expense_approval",
        json={"employee_email": "b@example.com", "amount_usd": 250, "description": "Flight"},
        headers={"X-Relay-Secret": "whsec_expense_774"},
    )
    large_run = ok_large.json()["run_id"]
    assert run_once() is True
    assert client.get(f"/runs/{large_run}", headers=auth_headers).json()["status"] == "waiting_approval"

    aprs = client.get("/approvals?status=pending", headers=auth_headers).json()
    match = next(a for a in aprs if a["run_id"] == large_run)
    assert client.post(f"/approvals/{match['id']}/approve", headers=auth_headers).status_code == 200

    assert run_once() is True
    run_detail = client.get(f"/runs/{large_run}", headers=auth_headers).json()
    assert run_detail["status"] == "succeeded"
    assert len(recorded_calls) == 2
    assert all(key is not None for _, _, key in recorded_calls)


def test_idempotency_key_reused_across_transient_retries(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_keys: list[str] = []
    attempts = {"count": 0}

    def flaky_req(method: str, url: str, headers=None, **kwargs):
        seen_keys.append((headers or {}).get("Idempotency-Key", ""))
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise TransientStepError("Simulated 503 outage")
        return 200, {"delivered": True, "notification_id": "ntf_retry"}

    monkeypatch.setattr("src.engine.nodes._request_with_timeout", flaky_req)
    monkeypatch.setenv("RETRY_BASE_DELAY_SECONDS", "0.01")
    from src.core.config import get_settings

    get_settings.cache_clear()

    wf = {
        "id": "wf_retry_idem",
        "name": "Retry Idempotency",
        "trigger": {"type": "manual"},
        "entry": "n1",
        "limits": {"max_steps": 5},
        "nodes": [
            {
                "id": "n1",
                "type": "notify",
                "params": {"channel": "chat", "to": "#ops", "message": "hi"},
                "next": None,
            }
        ],
    }
    client.post("/workflows", json=wf, headers=auth_headers)
    client.post("/workflows/wf_retry_idem/publish", headers=auth_headers)
    run_id = client.post("/workflows/wf_retry_idem/trigger", json={"input": {}}, headers=auth_headers).json()["run_id"]

    assert run_once() is True
    run_data = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert run_data["status"] == "succeeded"
    assert len(seen_keys) == 2
    assert seen_keys[0] == seen_keys[1]  # Exact same idempotency key on retry!
    assert seen_keys[0] == f"{run_id}:n1:1"


def test_runaway_workflow_stops_at_max_steps(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "src.engine.nodes._request_with_timeout",
        lambda *a, **kw: (200, {"order_id": "ord_2001", "status": "processing"}),
    )
    run_id = client.post("/workflows/wf_runaway/trigger", json={"input": {}}, headers=auth_headers).json()["run_id"]

    # Process until terminal (4 loops * 1s delay = ~4s)
    import time

    for _ in range(40):
        run_once()
        status = client.get(f"/runs/{run_id}", headers=auth_headers).json()["status"]
        if status in ("failed", "succeeded", "cancelled"):
            break
        time.sleep(0.25)

    run_data = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert run_data["status"] == "failed"
    assert run_data["steps_executed"] == 12
    assert "max_steps" in (run_data.get("error") or "").lower()


def test_snapshot_isolation_and_crash_lease_reclamation(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "src.engine.nodes._request_with_timeout",
        lambda *a, **kw: (200, {"delivered": True, "notification_id": "ntf_snap"}),
    )

    # Trigger large expense -> pauses at approval
    run_id = client.post(
        "/hooks/wf_expense_approval",
        json={"employee_email": "s@example.com", "amount_usd": 300, "description": "Laptop"},
        headers={"X-Relay-Secret": "whsec_expense_774"},
    ).json()["run_id"]
    assert run_once() is True

    # Edit & republish wf_expense_approval while run is paused
    wf = client.get("/workflows/wf_expense_approval", headers=auth_headers).json()["definition"]
    for node in wf["nodes"]:
        if node["id"] == "approved_notice":
            node["params"]["subject"] = "CHANGED SUBJECT"
    client.put("/workflows/wf_expense_approval", json=wf, headers=auth_headers)
    client.post("/workflows/wf_expense_approval/publish", headers=auth_headers)

    # Approve and simulate a crashed worker holding an expired lease
    aprs = client.get("/approvals?status=pending", headers=auth_headers).json()
    apr = next(a for a in aprs if a["run_id"] == run_id)
    client.post(f"/approvals/{apr['id']}/approve", headers=auth_headers)

    with db_session() as session:
        job = session.query(QueueJobModel).filter(QueueJobModel.run_id == run_id, QueueJobModel.status == "pending").one()
        job.status = "leased"
        job.lease_owner = "crashed-worker-99"
        job.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=60)

    # New worker reclaims expired lease and finishes using original snapshot
    assert run_once(worker_id="new-worker-1") is True
    run_data = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert run_data["status"] == "succeeded"
    notice_step = next(s for s in run_data["steps"] if s["node_id"] == "approved_notice")
    assert notice_step["input"]["subject"] == "Expense approved"  # Original snapshot preserved!


def test_cancel_run_and_409_on_terminal(client: TestClient, auth_headers: dict[str, str]) -> None:
    run_id = client.post("/workflows/wf_runaway/trigger", json={"input": {}}, headers=auth_headers).json()["run_id"]
    c1 = client.post(f"/runs/{run_id}/cancel", headers=auth_headers)
    assert c1.status_code == 200
    assert c1.json()["status"] == "cancelled"

    c2 = client.post(f"/runs/{run_id}/cancel", headers=auth_headers)
    assert c2.status_code == 409
