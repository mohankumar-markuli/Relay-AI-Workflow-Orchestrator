"""Durable workflow orchestration engine.

The engine is a deterministic state machine driven entirely by the persisted run
document. Each loop iteration:

1. reloads the run (cheap single-document read) to observe cancellation,
2. enforces caps (``max_steps``, ``timeout_seconds``, ``max_ai_tokens``),
3. records the step as ``running`` *before* any side effect (with its stable
   idempotency key),
4. executes the node (retrying transient failures with exponential backoff),
5. atomically persists the result **and** advances ``current_node_id``.

Resume after a crash needs no special code path: the next worker reloads the
run, finds the in-flight step at ``steps[steps_executed]`` and re-executes it
with the *same* idempotency key, so the mock world absorbs any replay.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

from src.ai.provider import AIProvider, build_ai_provider
from src.core.config import get_settings
from src.core.exceptions import PermanentStepError, TemplateResolutionError, TransientStepError
from src.db.mongo import as_utc, utcnow
from src.db.repositories import TERMINAL_STATUSES, Repositories
from src.engine.nodes import (
    NodeExecutionResult,
    execute_ai,
    execute_condition,
    execute_http_request,
    execute_notify,
    execute_order_action,
)
from src.engine.templates import resolve_value

logger = logging.getLogger("relay.engine")

SIDE_EFFECT_TYPES = frozenset({"notify", "order_action", "http_request"})
RETRYABLE_TYPES = frozenset({"http_request", "notify", "order_action", "ai"})


def idempotency_key(run_id: str, node_id: str, sequence: int) -> str:
    """Stable per step execution: identical across retries and crash-resumes.

    The sequence distinguishes legitimate loop iterations of the same node;
    the attempt number is deliberately NOT included.
    """
    return f"{run_id}:{node_id}:{sequence}"


def approval_id_for(run_id: str, sequence: int) -> str:
    """Deterministic approval id so re-executing an approval node never duplicates it."""
    return f"apr_{run_id.removeprefix('run_')}_{sequence}"


def _duration_ms(started_at: datetime | None, finished_at: datetime) -> int:
    start = as_utc(started_at) or finished_at
    return max(0, int((finished_at - start).total_seconds() * 1000))


def _build_context(run: dict[str, Any]) -> dict[str, Any]:
    """Template context from the trigger body plus outputs of succeeded steps.

    Later executions of the same node (loops) overwrite earlier ones, which is
    the intuitive "latest value" semantics.
    """
    nodes_ctx: dict[str, Any] = {}
    for step in run.get("steps") or []:
        if step.get("status") == "succeeded":
            nodes_ctx[step["node_id"]] = {"output": step.get("output") or {}}
    return {"trigger": {"body": run.get("input") or {}}, "nodes": nodes_ctx}


class RunExecutor:
    """Executes one leased run until it finishes, pauses, yields or loses its lease."""

    def __init__(
        self,
        repos: Repositories,
        run_id: str,
        worker_id: str,
        ai_provider: AIProvider | None = None,
    ) -> None:
        self.repos = repos
        self.run_id = run_id
        self.worker_id = worker_id
        self._ai_provider = ai_provider
        self.settings = get_settings()

    # ------------------------------------------------------------------ helpers
    @property
    def ai_provider(self) -> AIProvider:
        if self._ai_provider is None:
            self._ai_provider = build_ai_provider()
        return self._ai_provider

    def _release(self, available_at: datetime | None = None) -> None:
        self.repos.queue.release(self.run_id, self.worker_id, available_at=available_at)

    def _renew_lease(self) -> None:
        self.repos.queue.renew(self.run_id, self.worker_id, self.settings.worker_lease_seconds)

    def _fail(self, run: dict[str, Any], reason: str, step_index: int | None = None) -> None:
        step_fields = None
        if step_index is not None:
            now = utcnow()
            steps = run.get("steps") or []
            started = steps[step_index].get("started_at") if step_index < len(steps) else None
            step_fields = {
                "status": "failed",
                "error": reason,
                "finished_at": now,
                "duration_ms": _duration_ms(started, now),
            }
        self.repos.runs.finish(self.run_id, "failed", error=reason, step_index=step_index, step_fields=step_fields)
        logger.info("run %s failed: %s", self.run_id, reason)
        self._release()

    def _cancel(self, run: dict[str, Any], reason: str = "Cancelled by user") -> None:
        self.repos.runs.finish(self.run_id, "cancelled", error=reason)
        self.repos.runs.close_waiting_steps(run)
        self.repos.approvals.close_pending_for_run(self.run_id)
        self._release()

    # --------------------------------------------------------------- approvals
    def _try_resume_approval(self, run: dict[str, Any]) -> bool:
        """Handle a run parked in waiting_approval. Returns True if it may continue."""
        n = run["steps_executed"]
        steps = run.get("steps") or []
        if n >= len(steps) or steps[n].get("type") != "approval":
            return False
        step = steps[n]
        approval = self.repos.approvals.get(step.get("approval_id") or approval_id_for(self.run_id, n + 1))
        if approval is None:
            return False

        if approval["status"] == "approved":
            node = self._nodes().get(step["node_id"], {})
            decision = {
                "decision": "approved",
                "decided_by": approval.get("decided_by"),
                "approval_id": approval["_id"],
            }
            return self.repos.runs.resume_from_approval(self.run_id, n, decision, node.get("next"))

        if approval["status"] == "rejected":
            self.repos.runs.finish(
                self.run_id,
                "cancelled",
                error=f"Rejected at approval gate '{step['node_id']}' by {approval.get('decided_by')}",
                step_index=n,
                step_fields={"status": "cancelled", "finished_at": utcnow()},
                from_statuses=["waiting_approval"],
            )
        return False

    def _nodes(self) -> dict[str, dict[str, Any]]:
        if not hasattr(self, "_nodes_cache"):
            run = self.repos.runs.get(self.run_id) or {}
            snapshot = run.get("definition_snapshot") or {}
            self._nodes_cache = {n["id"]: n for n in snapshot.get("nodes", [])}
        return self._nodes_cache

    # -------------------------------------------------------------- main loop
    def execute(self) -> None:
        run = self.repos.runs.get(self.run_id)
        if run is None or run["status"] in TERMINAL_STATUSES:
            self._release()
            return

        if run.get("cancel_requested"):
            self._cancel(run)
            return

        if run["status"] == "waiting_approval":
            if not self._try_resume_approval(run):
                self._release()
                return

        if self.repos.runs.mark_running(self.run_id) is None:
            run = self.repos.runs.get(self.run_id) or run
            if run.get("cancel_requested") and run["status"] not in TERMINAL_STATUSES:
                self._cancel(run)
            else:
                self._release()
            return

        while True:
            run = self.repos.runs.get(self.run_id)
            if run is None or run["status"] != "running":
                self._release()
                return
            if run.get("cancel_requested"):
                self._cancel(run)
                return
            if not self._step(run):
                return

    def _step(self, run: dict[str, Any]) -> bool:
        """Execute one node. Returns True to keep looping, False when the job is released."""
        definition = run["definition_snapshot"]
        nodes = {n["id"]: n for n in definition.get("nodes", [])}
        limits = definition.get("limits") or {}
        max_steps = int(limits.get("max_steps") or 100)
        timeout_seconds = limits.get("timeout_seconds")
        max_ai_tokens = limits.get("max_ai_tokens")

        node_id = run.get("current_node_id")
        if node_id is None:
            self.repos.runs.finish(self.run_id, "succeeded")
            self._release()
            return False

        n = int(run["steps_executed"])
        sequence = n + 1

        # ---- caps (engine-enforced, independent of any model output) ----
        if n >= max_steps:
            self._fail(run, f"Run stopped: max_steps cap ({max_steps}) exceeded at node '{node_id}'.")
            return False
        if timeout_seconds and float(timeout_seconds) > 0 and run.get("started_at"):
            elapsed = (utcnow() - as_utc(run["started_at"])).total_seconds()
            if elapsed > float(timeout_seconds):
                self._fail(run, f"Run stopped: timeout_seconds cap ({timeout_seconds}s) exceeded.")
                return False

        node = nodes.get(node_id)
        if node is None:
            self._fail(run, f"Node '{node_id}' not found in the run's definition snapshot.")
            return False
        node_type = node["type"]

        steps = run.get("steps") or []
        existing = steps[n] if len(steps) > n else None

        # ---- durable delay resume ----
        if node_type == "delay" and existing and existing.get("status") == "waiting":
            resume_at = as_utc(datetime.fromisoformat((existing.get("output") or {})["resume_at"]))
            now = utcnow()
            if now < resume_at:
                self._release(available_at=resume_at)
                return False
            self.repos.runs.complete_step(
                self.run_id,
                n,
                {"status": "succeeded", "finished_at": now, "duration_ms": _duration_ms(existing.get("started_at"), now)},
                node.get("next"),
            )
            return True

        # ---- template resolution (strict) ----
        try:
            resolved = resolve_value(node.get("params") or {}, _build_context(run))
        except TemplateResolutionError as exc:
            if existing is None:
                self.repos.runs.start_step(self.run_id, n, self._new_step(node, sequence, node.get("params"), None))
                run = self.repos.runs.get(self.run_id) or run
            self._fail(run, exc.message, step_index=n)
            return False

        key = idempotency_key(self.run_id, node_id, sequence) if node_type in SIDE_EFFECT_TYPES else None

        # ---- record the step BEFORE executing (crash window starts here) ----
        if existing is None:
            if not self.repos.runs.start_step(self.run_id, n, self._new_step(node, sequence, resolved, key)):
                # Another worker progressed this run (our lease is stale): stop touching it.
                self._release()
                return False
            run = self.repos.runs.get(self.run_id) or run
            existing = run["steps"][n]

        # ---- delay: yield the worker; the queue wakes us at resume_at ----
        if node_type == "delay":
            seconds = float(resolved.get("seconds", 0) or 0)
            if seconds <= 0:
                now = utcnow()
                self.repos.runs.complete_step(
                    self.run_id, n, {"status": "succeeded", "output": {"delayed_seconds": 0}, "finished_at": now, "duration_ms": 0}, node.get("next")
                )
                return True
            resume_at = utcnow() + timedelta(seconds=seconds)
            self.repos.runs.update_step(
                self.run_id, n, {"status": "waiting", "output": {"delayed_seconds": seconds, "resume_at": resume_at.isoformat()}}
            )
            self._release(available_at=resume_at)
            return False

        # ---- approval: create (idempotently) and park the run ----
        if node_type == "approval":
            apr_id = approval_id_for(self.run_id, sequence)
            message = str(resolved.get("message") or f"Approval required for {node_id}")
            self.repos.approvals.create_if_absent(apr_id, self.run_id, node_id, sequence, message)
            self.repos.runs.pause_for_approval(self.run_id, n, apr_id)
            self._release()
            return False

        # ---- approval gate for sensitive nodes: a DB query, not a prompt ----
        if self._requires_approval(node_type) and not self.repos.approvals.has_approved(self.run_id):
            self._fail(
                run,
                f"Approval gate blocked '{node_id}' ({node_type}): no approved approval record exists for this run.",
                step_index=n,
            )
            return False

        if node_type == "ai" and max_ai_tokens and int(max_ai_tokens) > 0 and run.get("ai_tokens_used", 0) >= int(max_ai_tokens):
            self._fail(run, f"Run stopped: max_ai_tokens cap ({max_ai_tokens}) exceeded.", step_index=n)
            return False

        # ---- execute with retries ----
        result, error = self._execute_with_retries(node, resolved, key, n, int(existing.get("attempt") or 1))
        now = utcnow()
        if error is not None or result is None:
            self._fail(self.repos.runs.get(self.run_id) or run, error or "Unknown step failure", step_index=n)
            return False

        tokens = (result.tokens_prompt or 0) + (result.tokens_completion or 0)
        step_fields: dict[str, Any] = {
            "status": "succeeded",
            "output": result.output,
            "tokens_prompt": result.tokens_prompt,
            "tokens_completion": result.tokens_completion,
            "finished_at": now,
            "duration_ms": _duration_ms(existing.get("started_at"), now),
        }
        if node_type == "ai":
            step_fields["attempt"] = result.attempts_used
        # Persist-then-advance in ONE atomic document update.
        if not self.repos.runs.complete_step(self.run_id, n, step_fields, result.next_node_id, tokens=tokens):
            self._release()
            return False
        return True

    # -------------------------------------------------------------- internals
    @staticmethod
    def _requires_approval(node_type: str) -> bool:
        from src.engine.catalog import get_node_spec

        spec = get_node_spec(node_type) or {}
        return bool(spec.get("requires_approval"))

    @staticmethod
    def _new_step(node: dict[str, Any], sequence: int, resolved: Any, key: str | None) -> dict[str, Any]:
        return {
            "sequence": sequence,
            "node_id": node["id"],
            "type": node["type"],
            "status": "running",
            "attempt": 1,
            "input": resolved,
            "output": None,
            "error": None,
            "attempt_errors": [],
            "tokens_prompt": None,
            "tokens_completion": None,
            "idempotency_key": key,
            "started_at": utcnow(),
            "finished_at": None,
            "duration_ms": None,
        }

    def _execute_with_retries(
        self,
        node: dict[str, Any],
        resolved: dict[str, Any],
        key: str | None,
        n: int,
        first_attempt: int,
    ) -> tuple[NodeExecutionResult | None, str | None]:
        node_type = node["type"]
        max_attempts = max(self.settings.max_node_retries, first_attempt) if node_type in RETRYABLE_TYPES else first_attempt
        attempt_errors: list[str] = []

        for attempt in range(first_attempt, max_attempts + 1):
            self.repos.runs.update_step(self.run_id, n, {"attempt": attempt})
            try:
                return self._dispatch(node, resolved, key), None
            except TransientStepError as exc:
                attempt_errors.append(f"attempt {attempt}: {exc.message}")
                self.repos.runs.update_step(self.run_id, n, {"attempt_errors": attempt_errors})
                if attempt < max_attempts:
                    backoff = min(self.settings.retry_base_delay_seconds * (2 ** (attempt - first_attempt)), 8.0)
                    time.sleep(backoff)
                    self._renew_lease()
                    continue
                return None, f"{exc.message} (gave up after {attempt} attempts)"
            except PermanentStepError as exc:
                attempt_errors.append(f"attempt {attempt}: {exc.message}")
                self.repos.runs.update_step(self.run_id, n, {"attempt_errors": attempt_errors})
                return None, exc.message
        return None, "Retry budget exhausted"

    def _dispatch(self, node: dict[str, Any], resolved: dict[str, Any], key: str | None) -> NodeExecutionResult:
        node_type = node["type"]
        if node_type == "http_request":
            return execute_http_request(node, resolved, key or "")
        if node_type == "condition":
            return execute_condition(node, resolved)
        if node_type == "notify":
            return execute_notify(node, resolved, key or "")
        if node_type == "order_action":
            return execute_order_action(node, resolved, key or "")
        if node_type == "ai":
            return execute_ai(node, resolved, self.ai_provider)
        raise PermanentStepError(f"Unsupported node type '{node_type}'.")


def process_run(
    repos: Repositories,
    run_id: str,
    worker_id: str,
    ai_provider: AIProvider | None = None,
) -> None:
    """Entry point used by the worker for one leased queue job."""
    RunExecutor(repos, run_id, worker_id, ai_provider=ai_provider).execute()
