"""Integration tests: API + durable queue + worker + engine over an in-memory MongoDB.

Side effects are routed to a fake "world" that implements the same
Idempotency-Key replay semantics as relay/scripts/mock_world.py, so the tests
can assert exactly-once behaviour across retries and simulated crashes.
"""

from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from src.core.exceptions import TransientStepError
from src.db.mongo import utcnow
from src.db.repositories import Repositories, RunRepository
from src.worker.runner import run_once


class FakeWorld:
    """Records calls and absorbs replays of the same Idempotency-Key."""

    def __init__(self, response: dict[str, Any] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.executed: list[dict[str, Any]] = []
        self._seen: dict[str, Any] = {}
        self.response = response or {"delivered": True, "notification_id": "ntf_1"}

    def __call__(self, method: str, url: str, headers: dict[str, str] | None = None, json_body: Any = None, **_: Any):
        key = (headers or {}).get("Idempotency-Key")
        call = {"method": method, "url": url, "key": key, "body": json_body}
        self.calls.append(call)
        if key and key in self._seen:
            return 200, self._seen[key]
        self.executed.append(call)
        if key:
            self._seen[key] = self.response
        return 200, self.response


def _publish(client: TestClient, headers: dict[str, str], definition: dict[str, Any]) -> None:
    assert client.post("/workflows", json=definition, headers=headers).status_code == 201
    assert client.post(f"/workflows/{definition['id']}/publish", headers=headers).status_code == 200


def _drain(max_jobs: int = 20) -> None:
    for _ in range(max_jobs):
        if not run_once():
            return


def test_webhook_secret_and_approval_lifecycle(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    world = FakeWorld()
    monkeypatch.setattr("src.engine.nodes._request_with_timeout", world)

    small = {"employee_email": "a@example.com", "amount_usd": 40, "description": "Lunch"}
    assert client.post("/hooks/wf_expense_approval", json=small, headers={"X-Relay-Secret": "wrong"}).status_code == 403
    assert client.post("/hooks/wf_expense_approval", json=small).status_code == 401

    small_run = client.post(
        "/hooks/wf_expense_approval", json=small, headers={"X-Relay-Secret": "whsec_expense_774"}
    ).json()["run_id"]
    _drain()
    assert client.get(f"/runs/{small_run}", headers=auth_headers).json()["status"] == "succeeded"

    large = {"employee_email": "b@example.com", "amount_usd": 250, "description": "Flight"}
    large_run = client.post(
        "/hooks/wf_expense_approval", json=large, headers={"X-Relay-Secret": "whsec_expense_774"}
    ).json()["run_id"]
    _drain()
    assert client.get(f"/runs/{large_run}", headers=auth_headers).json()["status"] == "waiting_approval"

    pending = client.get("/approvals?status=pending", headers=auth_headers).json()
    apr = next(a for a in pending if a["run_id"] == large_run)
    assert "$250" in apr["message"]
    assert client.post(f"/approvals/{apr['id']}/approve", headers=auth_headers).status_code == 200
    assert client.post(f"/approvals/{apr['id']}/approve", headers=auth_headers).status_code == 409

    _drain()
    detail = client.get(f"/runs/{large_run}", headers=auth_headers).json()
    assert detail["status"] == "succeeded"
    gate = next(s for s in detail["steps"] if s["node_id"] == "finance_gate")
    assert gate["output"]["decision"] == "approved"
    assert gate["output"]["decided_by"] == "demo-operator"
    assert len(world.executed) == 2
    assert all(c["key"] for c in world.executed)


def test_reject_cancels_run(client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    world = FakeWorld()
    monkeypatch.setattr("src.engine.nodes._request_with_timeout", world)
    run_id = client.post(
        "/workflows/wf_expense_approval/trigger",
        json={"input": {"employee_email": "c@example.com", "amount_usd": 999, "description": "TV"}},
        headers=auth_headers,
    ).json()["run_id"]
    _drain()
    apr = client.get("/approvals?status=pending", headers=auth_headers).json()[0]
    assert client.post(f"/approvals/{apr['id']}/reject", headers=auth_headers).status_code == 200

    detail = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert detail["status"] == "cancelled"
    assert "Rejected" in detail["error"]
    assert world.executed == []


def test_idempotency_key_reused_across_transient_retries(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    keys: list[str] = []

    def flaky(method: str, url: str, headers: dict[str, str] | None = None, **_: Any):
        keys.append((headers or {}).get("Idempotency-Key", ""))
        if len(keys) == 1:
            raise TransientStepError("Simulated 503 outage")
        return 200, {"delivered": True, "notification_id": "ntf_retry"}

    monkeypatch.setattr("src.engine.nodes._request_with_timeout", flaky)
    _publish(
        client,
        auth_headers,
        {
            "id": "wf_retry_idem",
            "name": "Retry idempotency",
            "trigger": {"type": "manual"},
            "entry": "n1",
            "limits": {"max_steps": 5},
            "nodes": [{"id": "n1", "type": "notify", "params": {"channel": "chat", "to": "#ops", "message": "hi"}, "next": None}],
        },
    )
    run_id = client.post("/workflows/wf_retry_idem/trigger", json={"input": {}}, headers=auth_headers).json()["run_id"]
    _drain()

    detail = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert detail["status"] == "succeeded"
    assert detail["steps"][0]["attempt"] == 2
    assert len(detail["steps"][0]["attempt_errors"]) == 1
    assert keys == [f"{run_id}:n1:1", f"{run_id}:n1:1"]  # same key on retry, no attempt number


def test_crash_after_side_effect_before_persist_is_exactly_once(
    client: TestClient, auth_headers: dict[str, str], repos: Repositories, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The classic crash window: the email was sent but the step result was never persisted."""
    world = FakeWorld()
    monkeypatch.setattr("src.engine.nodes._request_with_timeout", world)

    original = RunRepository.complete_step
    crashed = {"done": False}

    def crash_once(self: RunRepository, *args: Any, **kwargs: Any) -> bool:
        if not crashed["done"]:
            crashed["done"] = True
            raise RuntimeError("simulated kill -9 between side effect and persist")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(RunRepository, "complete_step", crash_once)

    run_id = client.post(
        "/workflows/wf_slow_fulfillment/trigger",
        json={"input": {"order_id": "ord_2003", "customer_email": "lena@example.com"}},
        headers=auth_headers,
    ).json()["run_id"]

    with pytest.raises(RuntimeError):
        run_once(worker_id="worker-A")  # dies holding the lease

    job = repos.queue.col.find_one({"_id": run_id})
    assert job["status"] == "leased" and job["lease_owner"] == "worker-A"
    repos.queue.col.update_one({"_id": run_id}, {"$set": {"lease_expires_at": utcnow() - timedelta(seconds=1)}})

    run_once(worker_id="worker-B")  # reclaims the lease, re-sends with the SAME key

    confirm_calls = [c for c in world.calls if c["key"] == f"{run_id}:confirm:1"]
    assert len(confirm_calls) == 2  # sent twice ...
    assert len([c for c in world.executed if c["key"] == f"{run_id}:confirm:1"]) == 1  # ... executed once
    run = repos.runs.get(run_id)
    assert run["steps"][0]["status"] == "succeeded"
    assert run["steps"][1]["type"] == "delay" and run["steps"][1]["status"] == "waiting"


def test_lease_fencing_blocks_zombie_worker(repos: Repositories) -> None:
    """A worker whose view of the run is stale cannot overwrite newer progress."""
    wf = repos.workflows.get("wf_runaway")
    repos.runs.create("run_fence", wf, "manual", {})
    step = {"sequence": 1, "node_id": "check_order", "type": "http_request", "status": "running"}
    assert repos.runs.start_step("run_fence", 0, step) is True
    assert repos.runs.complete_step("run_fence", 0, {"status": "succeeded"}, "is_shipped") is True
    # zombie still believes steps_executed == 0
    assert repos.runs.complete_step("run_fence", 0, {"status": "succeeded"}, "is_shipped") is False
    assert repos.runs.start_step("run_fence", 0, step) is False
    assert repos.runs.get("run_fence")["steps_executed"] == 1


def test_runaway_workflow_stops_at_max_steps(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "src.engine.nodes._request_with_timeout",
        lambda *a, **kw: (200, {"order_id": "ord_2001", "status": "processing"}),
    )
    run_id = client.post("/workflows/wf_runaway/trigger", json={"input": {}}, headers=auth_headers).json()["run_id"]

    deadline = time.time() + 20
    status = "queued"
    while time.time() < deadline and status not in ("failed", "succeeded", "cancelled"):
        run_once()
        status = client.get(f"/runs/{run_id}", headers=auth_headers).json()["status"]
        time.sleep(0.2)

    detail = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert detail["status"] == "failed"
    assert detail["steps_executed"] == 12
    assert "max_steps cap (12)" in detail["error"]


def test_snapshot_isolation_and_crash_lease_reclamation(
    client: TestClient, auth_headers: dict[str, str], repos: Repositories, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = FakeWorld()
    monkeypatch.setattr("src.engine.nodes._request_with_timeout", world)

    run_id = client.post(
        "/hooks/wf_expense_approval",
        json={"employee_email": "s@example.com", "amount_usd": 300, "description": "Laptop"},
        headers={"X-Relay-Secret": "whsec_expense_774"},
    ).json()["run_id"]
    _drain()

    # Edit + republish while the run is paused at the approval gate.
    wf = client.get("/workflows/wf_expense_approval", headers=auth_headers).json()["definition"]
    assert wf["trigger"]["secret"] == "***redacted***"  # secrets never leave the API
    for node in wf["nodes"]:
        if node["id"] == "approved_notice":
            node["params"]["subject"] = "CHANGED SUBJECT"
    assert client.put("/workflows/wf_expense_approval", json=wf, headers=auth_headers).status_code == 200
    assert client.post("/workflows/wf_expense_approval/publish", headers=auth_headers).status_code == 200
    # the real secret survived the redacted round-trip
    assert repos.workflows.get("wf_expense_approval")["definition"]["trigger"]["secret"] == "whsec_expense_774"

    apr = next(a for a in client.get("/approvals?status=pending", headers=auth_headers).json() if a["run_id"] == run_id)
    client.post(f"/approvals/{apr['id']}/approve", headers=auth_headers)

    # A worker leased the job and was killed.
    repos.queue.col.update_one(
        {"_id": run_id},
        {"$set": {"status": "leased", "lease_owner": "crashed-worker", "lease_expires_at": utcnow() - timedelta(seconds=60)}},
    )
    assert run_once(worker_id="new-worker") is True

    detail = client.get(f"/runs/{run_id}", headers=auth_headers).json()
    assert detail["status"] == "succeeded"
    notice = next(s for s in detail["steps"] if s["node_id"] == "approved_notice")
    assert notice["input"]["subject"] == "Expense approved"  # original snapshot, not the edit


def test_cancel_semantics(client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.engine.nodes._request_with_timeout", FakeWorld())

    queued = client.post("/workflows/wf_runaway/trigger", json={"input": {}}, headers=auth_headers).json()["run_id"]
    first = client.post(f"/runs/{queued}/cancel", headers=auth_headers)
    assert first.status_code == 200 and first.json()["status"] == "cancelled"
    assert first.json()["steps"] == []  # nothing executed
    assert client.post(f"/runs/{queued}/cancel", headers=auth_headers).status_code == 409

    waiting = client.post(
        "/workflows/wf_expense_approval/trigger",
        json={"input": {"employee_email": "d@example.com", "amount_usd": 500, "description": "Desk"}},
        headers=auth_headers,
    ).json()["run_id"]
    _drain()
    assert client.post(f"/runs/{waiting}/cancel", headers=auth_headers).json()["status"] == "cancelled"
    assert client.get("/approvals?status=pending", headers=auth_headers).json() == []


def test_unknown_resources_and_auth(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.get("/workflows").status_code == 401
    assert client.get("/workflows", headers={"Authorization": "Bearer nope"}).status_code == 401
    missing = client.get("/runs/run_missing", headers=auth_headers)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "run_not_found"
    assert client.post("/approvals/apr_missing/approve", headers=auth_headers).status_code == 404

    draft = {
        "id": "wf_draft_only",
        "name": "Draft",
        "trigger": {"type": "manual"},
        "entry": "n1",
        "nodes": [{"id": "n1", "type": "delay", "params": {"seconds": 0}, "next": None}],
    }
    client.post("/workflows", json=draft, headers=auth_headers)
    blocked = client.post("/workflows/wf_draft_only/trigger", json={"input": {}}, headers=auth_headers)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "workflow_not_published"
