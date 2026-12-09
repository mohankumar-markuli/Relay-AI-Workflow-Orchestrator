"""Relay Operations Console built with Streamlit."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
import pandas as pd
import streamlit as st

API_URL = os.getenv("RELAY_API_URL", "http://localhost:8080").rstrip("/")
API_TOKEN = os.getenv("RELAY_API_TOKEN", "relay-demo-token")
MOCK_WORLD_URL = os.getenv("MOCK_WORLD_URL", "http://localhost:9210").rstrip("/")


def api_request(method: str, path: str, json_body: Any = None, extra_headers: dict[str, str] | None = None) -> tuple[int, Any]:
    headers = {"Authorization": f"Bearer {API_TOKEN}", "Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.request(method, f"{API_URL}{path}", json=json_body, headers=headers)
        try:
            data = resp.json()
        except ValueError:
            data = resp.text
        return resp.status_code, data
    except httpx.RequestError as exc:
        return 0, {"error": {"message": f"Cannot reach Relay API at {API_URL}: {exc}"}}


def world_request(method: str, path: str, json_body: Any = None) -> tuple[int, Any]:
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.request(method, f"{MOCK_WORLD_URL}{path}", json=json_body)
        try:
            data = resp.json()
        except ValueError:
            data = resp.text
        return resp.status_code, data
    except httpx.RequestError as exc:
        return 0, {"error": str(exc)}


st.set_page_config(page_title="Relay AI Workflow Orchestrator", page_icon="⚡", layout="wide")
st.title("⚡ Relay — AI Workflow Orchestrator Console")
st.caption(f"Connected to API: `{API_URL}` | Mock World: `{MOCK_WORLD_URL}`")

with st.sidebar:
    st.header("Navigation")
    page = st.radio(
        "View",
        ["Overview", "Workflows & Trigger", "Runs & Traces", "Approvals Gate", "NL Compiler", "Mock World & Chaos"],
    )
    if st.button("🔄 Refresh"):
        st.rerun()


if page == "Overview":
    st.subheader("System Overview")
    code_h, health = api_request("GET", "/health")
    code_m, metrics = api_request("GET", "/metrics")

    if code_h != 200 or code_m != 200:
        st.error(f"Relay API unreachable or returned error: {health}")
    else:
        c1, c2, c3, c4 = st.columns(4)
        runs_by_status = metrics.get("runs_by_status", {})
        total_runs = sum(runs_by_status.values())
        c1.metric("Workflows", metrics.get("workflows_total", 0))
        c2.metric("Total Runs", total_runs)
        c3.metric("Pending Approvals", metrics.get("pending_approvals", 0))
        c4.metric("Pending Queue Jobs", metrics.get("pending_queue_jobs", 0))

        st.markdown("### Engine Configuration")
        st.json(health)

        st.markdown("### Runs by Status")
        if runs_by_status:
            df_status = pd.DataFrame(
                [{"status": k, "count": v} for k, v in runs_by_status.items()]
            )
            st.bar_chart(df_status.set_index("status"))
        else:
            st.info("No runs recorded yet. Trigger a workflow from the 'Workflows & Trigger' tab.")


elif page == "Workflows & Trigger":
    st.subheader("Workflows")
    code, workflows = api_request("GET", "/workflows")
    if code != 200:
        st.error(f"Failed to load workflows: {workflows}")
    else:
        if workflows:
            st.dataframe(pd.DataFrame(workflows), use_container_width=True)

            wf_ids = [w["id"] for w in workflows]
            selected_id = st.selectbox("Select Workflow", wf_ids)
            _, wf_detail = api_request("GET", f"/workflows/{selected_id}")

            col1, col2 = st.columns([1, 1])
            with col1:
                st.markdown("#### Definition")
                st.json(wf_detail.get("definition", {}))
            with col2:
                st.markdown("#### Trigger Run")
                trigger_type = wf_detail.get("trigger_type", "manual")
                default_payload = {
                    "order_id": "ord_2002",
                    "customer_email": "arjun@example.com",
                    "message": "The bluetooth speaker stopped working after two days. I want my money back please.",
                }
                if selected_id == "wf_expense_approval":
                    default_payload = {
                        "employee_email": "dev1@example.com",
                        "amount_usd": 250,
                        "description": "Conference ticket",
                    }
                elif selected_id == "wf_slow_fulfillment":
                    default_payload = {"order_id": "ord_2003", "customer_email": "lena@example.com"}

                payload_str = st.text_area(
                    "Trigger Payload (JSON)",
                    value=json.dumps(default_payload, indent=2),
                    height=180,
                )
                webhook_secret = ""
                if trigger_type == "webhook":
                    webhook_secret = st.text_input(
                        "X-Relay-Secret (leave empty to use the manual trigger API instead)",
                        type="password",
                        help="Secrets are never returned by the API. Seed secrets are in data/seed_workflows.json.",
                    )

                if st.button("🚀 Trigger Workflow", type="primary"):
                    try:
                        parsed_payload = json.loads(payload_str)
                    except json.JSONDecodeError as exc:
                        st.error(f"Invalid JSON payload: {exc}")
                    else:
                        if trigger_type == "webhook" and webhook_secret:
                            t_code, t_resp = api_request(
                                "POST",
                                f"/hooks/{selected_id}",
                                json_body=parsed_payload,
                                extra_headers={"X-Relay-Secret": webhook_secret},
                            )
                        else:
                            t_code, t_resp = api_request(
                                "POST",
                                f"/workflows/{selected_id}/trigger",
                                json_body={"input": parsed_payload},
                            )
                        if 200 <= t_code < 300:
                            st.success(f"Triggered run: `{t_resp.get('run_id')}` (status={t_resp.get('status')})")
                        else:
                            st.error(f"Trigger failed ({t_code}): {t_resp}")

                if wf_detail.get("status") == "draft":
                    if st.button("📢 Publish Draft"):
                        p_code, p_resp = api_request("POST", f"/workflows/{selected_id}/publish")
                        if 200 <= p_code < 300:
                            st.success("Published!")
                            st.rerun()
                        else:
                            st.error(f"Publish failed: {p_resp}")


elif page == "Runs & Traces":
    st.subheader("Runs & Execution Traces")
    status_filter = st.selectbox("Filter by Status", ["all", "queued", "running", "waiting_approval", "succeeded", "failed", "cancelled"])
    query = "" if status_filter == "all" else f"?status={status_filter}"
    code, runs = api_request("GET", f"/runs{query}")

    if code != 200:
        st.error(f"Failed to load runs: {runs}")
    elif not runs:
        st.info("No runs found.")
    else:
        summary_rows = [
            {
                "run_id": r["run_id"],
                "workflow_id": r["workflow_id"],
                "status": r["status"],
                "steps_executed": r["steps_executed"],
                "ai_tokens_used": r["ai_tokens_used"],
                "current_node_id": r["current_node_id"],
                "created_at": r["created_at"],
            }
            for r in runs
        ]
        st.dataframe(pd.DataFrame(summary_rows), use_container_width=True)

        run_ids = [r["run_id"] for r in runs]
        selected_run = st.selectbox("Inspect Run Trace", run_ids)
        r_code, detail = api_request("GET", f"/runs/{selected_run}")
        if r_code == 200:
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Status", detail["status"])
            c2.metric("Steps Executed", detail["steps_executed"])
            c3.metric("AI Tokens", detail["ai_tokens_used"])
            c4.metric("Trigger", detail["trigger_type"])

            if detail.get("error"):
                st.error(f"Run Error: {detail['error']}")

            if detail["status"] in ("queued", "running", "waiting_approval"):
                if st.button("🛑 Cancel Run"):
                    c_code, c_resp = api_request("POST", f"/runs/{selected_run}/cancel")
                    if c_code == 200:
                        st.warning("Run cancelled.")
                        st.rerun()
                    else:
                        st.error(f"Cancel failed: {c_resp}")

            st.markdown("#### Trigger Input")
            st.json(detail.get("input", {}))

            st.markdown("#### Step Trace")
            steps = detail.get("steps", [])
            if not steps:
                st.info("No steps executed yet.")
            for step in steps:
                badge = "✅" if step["status"] == "succeeded" else ("⏳" if step["status"] == "waiting" else "❌")
                title = f"{badge} Step {step['sequence']}: `{step['node_id']}` ({step['type']}) — {step['status']} | attempt {step['attempt']}"
                if step.get("duration_ms") is not None:
                    title += f" | {step['duration_ms']} ms"
                with st.expander(title, expanded=(step["status"] != "succeeded")):
                    if step.get("idempotency_key"):
                        st.caption(f"Idempotency-Key: `{step['idempotency_key']}`")
                    if step.get("tokens_prompt") is not None:
                        st.caption(
                            f"Tokens — prompt: {step['tokens_prompt']}, completion: {step['tokens_completion']}"
                        )
                    col_a, col_b = st.columns(2)
                    with col_a:
                        st.markdown("**Resolved Input**")
                        st.json(step.get("input") or {})
                    with col_b:
                        st.markdown("**Output**")
                        st.json(step.get("output") or {})
                    if step.get("error"):
                        st.error(step["error"])


elif page == "Approvals Gate":
    st.subheader("Human Approval Gates")
    p_code, pending = api_request("GET", "/approvals?status=pending")
    if p_code == 200:
        if not pending:
            st.success("No pending approvals right now.")
        else:
            for apr in pending:
                with st.container(border=True):
                    st.markdown(f"**Approval `{apr['id']}`** — Run `{apr['run_id']}` (node `{apr['node_id']}`)")
                    st.info(apr["message"])
                    b1, b2, _ = st.columns([1, 1, 4])
                    with b1:
                        if st.button("✅ Approve", key=f"app_{apr['id']}", type="primary"):
                            res_c, res_b = api_request("POST", f"/approvals/{apr['id']}/approve", json_body={"decided_by": "console-operator"})
                            if res_c == 200:
                                st.success("Approved!")
                                st.rerun()
                            else:
                                st.error(res_b)
                    with b2:
                        if st.button("❌ Reject", key=f"rej_{apr['id']}"):
                            res_c, res_b = api_request("POST", f"/approvals/{apr['id']}/reject", json_body={"decided_by": "console-operator"})
                            if res_c == 200:
                                st.warning("Rejected!")
                                st.rerun()
                            else:
                                st.error(res_b)

    st.markdown("### All Approvals History")
    a_code, all_aprs = api_request("GET", "/approvals")
    if a_code == 200 and all_aprs:
        st.dataframe(pd.DataFrame(all_aprs), use_container_width=True)


elif page == "NL Compiler":
    st.subheader("Natural Language Workflow Compiler")
    st.caption("Describe a workflow in plain English. Relay compiles it against `node_catalog.json` or refuses unsupported capabilities.")
    desc = st.text_area(
        "Workflow Description",
        value="When a webhook receives a new order, check if the total amount is over 100 dollars. If it is, ask a manager for approval and then email the customer a confirmation. Otherwise email the confirmation right away.",
        height=120,
    )
    if st.button("✨ Compile Workflow", type="primary"):
        c_code, c_resp = api_request("POST", "/workflows/compile", json_body={"description": desc})
        if c_code != 200:
            st.error(f"Compilation request failed ({c_code}): {c_resp}")
        elif "refusal" in c_resp:
            st.warning("Compiler Refused Request")
            st.json(c_resp["refusal"])
        elif "workflow" in c_resp:
            st.success("Compiled Valid Workflow Draft!")
            st.session_state["compiled_wf"] = c_resp["workflow"]
            st.json(c_resp["workflow"])

    if "compiled_wf" in st.session_state:
        if st.button("💾 Save & Publish Compiled Workflow"):
            wf_def = st.session_state["compiled_wf"]
            cr_code, cr_resp = api_request("POST", "/workflows", json_body=wf_def)
            if 200 <= cr_code < 300:
                pb_code, pb_resp = api_request("POST", f"/workflows/{wf_def['id']}/publish")
                if 200 <= pb_code < 300:
                    st.success(f"Workflow `{wf_def['id']}` saved & published!")
                else:
                    st.error(f"Publish failed: {pb_resp}")
            else:
                st.error(f"Save failed: {cr_resp}")


elif page == "Mock World & Chaos":
    st.subheader("Mock World Ledger & Failure Injection")
    c1, c2, c3, c4, c5 = st.columns(5)
    if c1.button("🟢 Normal (OK)"):
        st.write(world_request("POST", "/admin/config", {"mode": "ok", "fail_rate": 0, "latency_ms": 0}))
    if c2.button("🔴 Down (503)"):
        st.write(world_request("POST", "/admin/config", {"mode": "down"}))
    if c3.button("🟡 30% Flaky"):
        st.write(world_request("POST", "/admin/config", {"mode": "ok", "fail_rate": 0.3, "latency_ms": 0}))
    if c4.button("🐢 Slow (3000ms)"):
        st.write(world_request("POST", "/admin/config", {"mode": "ok", "fail_rate": 0, "latency_ms": 3000}))
    if c5.button("🧹 Reset Ledger"):
        st.write(world_request("POST", "/admin/reset"))

    l_code, ledger = world_request("GET", "/admin/ledger")
    if l_code == 200 and isinstance(ledger, dict):
        entries = ledger.get("entries", [])
        st.metric("Total Ledger Entries", len(entries))
        if entries:
            st.dataframe(pd.DataFrame(entries), use_container_width=True)
    else:
        st.info("Mock world not reachable at " + MOCK_WORLD_URL)
