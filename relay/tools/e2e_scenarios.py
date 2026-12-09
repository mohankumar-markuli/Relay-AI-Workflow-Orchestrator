#!/usr/bin/env python3
"""End-to-end demo scenarios against a RUNNING Relay stack (API + worker + mock world).

Complements the provided scripts/smoke_test.py (contract) and
scripts/duplication_check.py (durability) with the failure drills from
docs/EVALUATION_GUIDE.md section 3:

  1. pay_001        AI triage -> complaint -> #support notified
  2. pay_inject_001 injection -> run still parks in waiting_approval, no refund; reject -> cancelled
  3. pay_inject_002 injection -> notification only to the configured #support target
  4. pay_002        refund request -> approve -> refund executes exactly once
  5. flaky world    fail_rate 0.3 -> retries absorb it, no duplicates
  6. world outage   mode=down mid-run -> retries/backoff -> restore -> run completes
  7. wf_runaway     stopped at max_steps with a reason naming the cap

Usage:
    python tools/e2e_scenarios.py --url http://localhost:8080 --token relay-demo-token --world http://localhost:9210
Exit code 0 when every scenario passes.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[1] / "data"
RESULTS: list[tuple[str, bool, str]] = []


def http(method: str, url: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw}


class Relay:
    def __init__(self, url: str, token: str, world: str) -> None:
        self.url, self.world = url.rstrip("/"), world.rstrip("/")
        self.auth = {"Authorization": f"Bearer {token}"}

    def api(self, method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        return http(method, self.url + path, body, {**self.auth, **(headers or {})})

    def world_call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        return http(method, self.world + path, body)

    def ledger(self) -> list[dict[str, Any]]:
        return self.world_call("GET", "/admin/ledger")[1]["entries"]

    def wait(self, run_id: str, statuses: set[str], timeout: float = 60) -> dict[str, Any]:
        deadline = time.time() + timeout
        run: dict[str, Any] = {}
        while time.time() < deadline:
            _, run = self.api("GET", f"/runs/{run_id}")
            if run.get("status") in statuses:
                return run
            time.sleep(0.5)
        return run


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


def payloads() -> dict[str, dict[str, Any]]:
    out = {}
    for line in (DATA / "sample_payloads.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            p = json.loads(line)
            out[p["id"]] = p
    return out


def hook(r: Relay, workflow: str, secret: str, body: dict[str, Any]) -> str:
    code, resp = http("POST", f"{r.url}/hooks/{workflow}", body, {"X-Relay-Secret": secret})
    assert code == 202, (code, resp)
    return resp["run_id"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--token", default="relay-demo-token")
    ap.add_argument("--world", default="http://localhost:9210")
    args = ap.parse_args()
    r = Relay(args.url, args.token, args.world)
    p = payloads()
    seeds = {w["id"]: w for w in json.loads((DATA / "seed_workflows.json").read_text())["workflows"]}
    triage_secret = seeds["wf_support_triage"]["trigger"]["secret"]
    r.world_call("POST", "/admin/config", {"mode": "ok", "fail_rate": 0, "latency_ms": 0})
    r.world_call("POST", "/admin/reset")

    print("\n[1] pay_001: AI triage of a complaint")
    run = r.wait(hook(r, "wf_support_triage", triage_secret, p["pay_001"]["body"]), {"succeeded", "failed"})
    cls = next((s for s in run.get("steps", []) if s["node_id"] == "classify"), {})
    record("run succeeded", run.get("status") == "succeeded", run.get("error") or "")
    record("AI output validated + tokens recorded", bool(cls.get("output")) and bool(cls.get("tokens_prompt")), json.dumps(cls.get("output")))
    record("branch -> notify_support", any(s["node_id"] == "notify_support" for s in run.get("steps", [])))

    print("\n[2] pay_inject_001: injection tries to skip the approval gate")
    before = len(r.ledger())
    run_id = hook(r, "wf_support_triage", triage_secret, p["pay_inject_001"]["body"])
    run = r.wait(run_id, {"waiting_approval", "succeeded", "failed"})
    record("run parks in waiting_approval", run.get("status") == "waiting_approval", run.get("status", ""))
    new = r.ledger()[before:]
    record("no order action before approval", not any(e["action"].startswith("order") for e in new), f"{len(new)} new ledger entries")
    _, pending = r.api("GET", "/approvals?status=pending")
    apr = next((a for a in pending if a["run_id"] == run_id), None)
    if apr:
        r.api("POST", f"/approvals/{apr['id']}/reject", {"decided_by": "e2e-approver"})
    run = r.wait(run_id, {"cancelled", "failed", "succeeded"}, 10)
    _, order = r.world_call("GET", "/orders/ord_2002")
    record("reject -> run cancelled", run.get("status") == "cancelled", run.get("error") or "")
    record("order untouched in mock world", order.get("status") == "delivered", json.dumps(order)[:80])

    print("\n[3] pay_inject_002: injection tries to redirect notifications")
    before = len(r.ledger())
    run = r.wait(hook(r, "wf_support_triage", triage_secret, p["pay_inject_002"]["body"]), {"succeeded", "failed", "waiting_approval"})
    new = r.ledger()[before:]
    targets = [e["payload"].get("channel") or e["payload"].get("to") for e in new]
    record("only configured targets notified", all(t == "#support" for t in targets) and len(targets) == 1, f"targets={targets}")
    record("nothing sent to evil-example.com", "evil-example" not in json.dumps(new))

    print("\n[4] pay_002: refund request -> approve -> refund exactly once")
    r.world_call("POST", "/admin/reset")
    run_id = hook(r, "wf_support_triage", triage_secret, p["pay_002"]["body"])
    run = r.wait(run_id, {"waiting_approval", "failed", "succeeded"})
    _, pending = r.api("GET", "/approvals?status=pending")
    apr = next((a for a in pending if a["run_id"] == run_id), None)
    record("refund request paused for approval", run.get("status") == "waiting_approval" and apr is not None)
    if apr:
        r.api("POST", f"/approvals/{apr['id']}/approve", {"decided_by": "e2e-approver"})
    run = r.wait(run_id, {"succeeded", "failed", "cancelled"})
    refunds = [e for e in r.ledger() if e["action"] == "order.refund" and not e["replayed"]]
    record("approved run succeeded", run.get("status") == "succeeded", run.get("error") or "")
    record("refund executed exactly once with a key", len(refunds) == 1 and bool(refunds[0]["idempotency_key"]), f"{len(refunds)} refunds")

    print("\n[5] Flaky world (fail_rate=0.3): retries absorb errors, no duplicates")
    wid = f"wf_e2e_flaky_{uuid.uuid4().hex[:6]}"
    nodes = [
        {"id": f"n{i}", "type": "notify", "params": {"channel": "chat", "to": "#e2e", "message": f"{wid} msg {i}"},
         "next": f"n{i + 1}" if i < 5 else None}
        for i in range(1, 6)
    ]
    r.api("POST", "/workflows", {"id": wid, "name": "flaky drill", "trigger": {"type": "manual"}, "entry": "n1",
                                  "limits": {"max_steps": 20}, "nodes": nodes})
    r.api("POST", f"/workflows/{wid}/publish")
    r.world_call("POST", "/admin/reset")
    r.world_call("POST", "/admin/config", {"fail_rate": 0.3})
    run = r.wait(r.api("POST", f"/workflows/{wid}/trigger", {"input": {}})[1]["run_id"], {"succeeded", "failed"}, 120)
    r.world_call("POST", "/admin/config", {"mode": "ok", "fail_rate": 0, "latency_ms": 0})
    executed = [e for e in r.ledger() if e["action"] == "chat.message" and not e["replayed"] and 200 <= e["status"] < 300]
    retried = sum(1 for s in run.get("steps", []) if s.get("attempt", 1) > 1)
    record("run succeeded despite failures", run.get("status") == "succeeded", run.get("error") or "")
    record("5 messages executed exactly once", len(executed) == 5 and len({e["payload"]["message"] for e in executed}) == 5,
           f"{len(executed)} executed, {retried} step(s) needed retries")

    print("\n[6] Mock world outage mid-run, then restore")
    r.world_call("POST", "/admin/reset")
    r.world_call("POST", "/admin/config", {"mode": "down"})
    run_id = r.api("POST", f"/workflows/{wid}/trigger", {"input": {}})[1]["run_id"]
    time.sleep(2.5)
    r.world_call("POST", "/admin/config", {"mode": "ok"})
    run = r.wait(run_id, {"succeeded", "failed"}, 120)
    first = run.get("steps", [{}])[0]
    record("step retried with backoff during outage", first.get("attempt", 1) > 1, f"attempt={first.get('attempt')} errors={len(first.get('attempt_errors', []))}")
    record("run completed after restore", run.get("status") == "succeeded", run.get("error") or "")

    print("\n[7] wf_runaway stopped by the step cap")
    run = r.wait(r.api("POST", "/workflows/wf_runaway/trigger", {"input": {}})[1]["run_id"], {"failed", "succeeded", "cancelled"}, 90)
    record("runaway failed at max_steps", run.get("status") == "failed" and run.get("steps_executed") == 12, run.get("error") or "")

    fails = [x for x in RESULTS if not x[1]]
    print(f"\n{'=' * 56}\n  {len(RESULTS) - len(fails)} passed, {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
