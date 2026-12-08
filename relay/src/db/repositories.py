"""Repository layer: every MongoDB read/write used by the API, engine and worker.

Design notes
------------
* **Run + steps live in one document.** A run's trace is an embedded ``steps``
  array where ``steps[i]`` is execution sequence ``i + 1``. Because MongoDB
  guarantees single-document atomicity, "persist the step result" and "advance
  the run pointer" happen in *one* ``update_one`` - the persist-then-advance
  guarantee needs no multi-document transaction.
* **Optimistic fencing.** Every engine write is conditional on
  ``steps_executed == n``. A zombie worker whose lease expired cannot overwrite
  progress made by the worker that reclaimed the run.
* **One queue job per run.** ``queue_jobs._id == run_id``; enqueueing is an
  upsert, so duplicate wake-ups collapse into a single job.
* **Lease-checked release.** A worker only releases/reschedules a job it still
  owns, so an API wake-up (e.g. an approval) issued mid-flight is never lost.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from pymongo import DESCENDING, ReturnDocument
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from src.core.exceptions import ConflictError
from src.db.mongo import APPROVALS, QUEUE_JOBS, RUNS, SCHEDULES, WORKFLOWS, get_db, utcnow

TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})

# Fields excluded from run listings (snapshot and trace can be large)
_RUN_SUMMARY_PROJECTION = {"definition_snapshot": 0, "steps": 0}


class WorkflowRepository:
    def __init__(self, db: Database) -> None:
        self.col = db[WORKFLOWS]

    def get(self, workflow_id: str) -> dict[str, Any] | None:
        return self.col.find_one({"_id": workflow_id})

    def list(self) -> list[dict[str, Any]]:
        return list(self.col.find({}).sort("created_at", DESCENDING))

    def insert(self, definition: dict[str, Any], status: str = "draft") -> dict[str, Any]:
        now = utcnow()
        doc = {
            "_id": str(definition["id"]),
            "name": str(definition.get("name") or definition["id"]),
            "description": str(definition.get("description") or ""),
            "status": status,
            "definition": definition,
            "created_at": now,
            "updated_at": now,
        }
        try:
            self.col.insert_one(doc)
        except DuplicateKeyError as exc:
            raise ConflictError(f"Workflow '{doc['_id']}' already exists.", code="workflow_exists") from exc
        return doc

    def insert_if_absent(self, definition: dict[str, Any], status: str) -> bool:
        now = utcnow()
        result = self.col.update_one(
            {"_id": str(definition["id"])},
            {
                "$setOnInsert": {
                    "name": str(definition.get("name") or definition["id"]),
                    "description": str(definition.get("description") or ""),
                    "status": status,
                    "definition": definition,
                    "created_at": now,
                    "updated_at": now,
                }
            },
            upsert=True,
        )
        return result.upserted_id is not None

    def update_definition(self, workflow_id: str, definition: dict[str, Any]) -> dict[str, Any] | None:
        return self.col.find_one_and_update(
            {"_id": workflow_id},
            {
                "$set": {
                    "name": str(definition.get("name") or workflow_id),
                    "description": str(definition.get("description") or ""),
                    "definition": definition,
                    "status": "draft",
                    "updated_at": utcnow(),
                }
            },
            return_document=ReturnDocument.AFTER,
        )

    def set_status(self, workflow_id: str, status: str) -> dict[str, Any] | None:
        return self.col.find_one_and_update(
            {"_id": workflow_id},
            {"$set": {"status": status, "updated_at": utcnow()}},
            return_document=ReturnDocument.AFTER,
        )

    def count(self) -> int:
        return self.col.count_documents({})


class RunRepository:
    def __init__(self, db: Database) -> None:
        self.col = db[RUNS]

    # ---- creation & reads -------------------------------------------------
    def create(
        self,
        run_id: str,
        workflow: dict[str, Any],
        trigger_type: str,
        input_data: dict[str, Any],
    ) -> dict[str, Any]:
        definition = workflow["definition"]
        doc = {
            "_id": run_id,
            "workflow_id": workflow["_id"],
            "definition_snapshot": definition,  # immutable copy for this run
            "status": "queued",
            "trigger_type": trigger_type,
            "input": input_data,
            "current_node_id": definition.get("entry"),
            "steps_executed": 0,
            "ai_tokens_used": 0,
            "error": None,
            "cancel_requested": False,
            "steps": [],
            "created_at": utcnow(),
            "started_at": None,
            "finished_at": None,
        }
        self.col.insert_one(doc)
        return doc

    def get(self, run_id: str) -> dict[str, Any] | None:
        return self.col.find_one({"_id": run_id})

    def list(self, workflow_id: str | None, status: str | None, limit: int) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if workflow_id:
            query["workflow_id"] = workflow_id
        if status:
            query["status"] = status
        cursor = self.col.find(query, _RUN_SUMMARY_PROJECTION).sort("created_at", DESCENDING).limit(limit)
        return list(cursor)

    def count_by_status(self) -> dict[str, int]:
        pipeline = [{"$group": {"_id": "$status", "count": {"$sum": 1}}}]
        return {row["_id"]: row["count"] for row in self.col.aggregate(pipeline)}

    # ---- state transitions used by the engine -----------------------------
    def mark_running(self, run_id: str) -> dict[str, Any] | None:
        """queued -> running (or keep running on resume). Returns None if not allowed."""
        doc = self.col.find_one_and_update(
            {"_id": run_id, "status": {"$in": ["queued", "running"]}, "cancel_requested": False},
            {"$set": {"status": "running"}},
            return_document=ReturnDocument.AFTER,
        )
        if doc is not None and doc.get("started_at") is None:
            self.ensure_started_at(run_id)
            doc = self.get(run_id)
        return doc

    def ensure_started_at(self, run_id: str) -> None:
        self.col.update_one({"_id": run_id, "started_at": None}, {"$set": {"started_at": utcnow()}})

    def start_step(self, run_id: str, n: int, step: dict[str, Any]) -> bool:
        """Append the step for sequence n+1 unless it already exists (resume)."""
        result = self.col.update_one(
            {"_id": run_id, "steps_executed": n, "steps": {"$size": n}},
            {"$push": {"steps": step}, "$set": {"current_node_id": step["node_id"]}},
        )
        return result.modified_count == 1

    def update_step(self, run_id: str, n: int, fields: dict[str, Any]) -> bool:
        update = {f"steps.{n}.{k}": v for k, v in fields.items()}
        result = self.col.update_one({"_id": run_id, "steps_executed": n}, {"$set": update})
        return result.modified_count == 1

    def complete_step(
        self,
        run_id: str,
        n: int,
        step_fields: dict[str, Any],
        next_node_id: str | None,
        tokens: int = 0,
        extra_run_fields: dict[str, Any] | None = None,
    ) -> bool:
        """Atomically persist step n's result AND advance the run pointer."""
        update_set = {f"steps.{n}.{k}": v for k, v in step_fields.items()}
        update_set["current_node_id"] = next_node_id
        if extra_run_fields:
            update_set.update(extra_run_fields)
        result = self.col.update_one(
            {"_id": run_id, "steps_executed": n},
            {"$set": update_set, "$inc": {"steps_executed": 1, "ai_tokens_used": int(tokens)}},
        )
        return result.modified_count == 1

    def pause_for_approval(self, run_id: str, n: int, approval_id: str) -> bool:
        result = self.col.update_one(
            {"_id": run_id, "steps_executed": n, "status": "running"},
            {
                "$set": {
                    f"steps.{n}.status": "waiting",
                    f"steps.{n}.approval_id": approval_id,
                    f"steps.{n}.output": {"approval_id": approval_id},
                    "status": "waiting_approval",
                }
            },
        )
        return result.modified_count == 1

    def resume_from_approval(self, run_id: str, n: int, decision: dict[str, Any], next_node_id: str | None) -> bool:
        now = utcnow()
        result = self.col.update_one(
            {"_id": run_id, "steps_executed": n, "status": "waiting_approval"},
            {
                "$set": {
                    f"steps.{n}.status": "succeeded",
                    f"steps.{n}.output": decision,
                    f"steps.{n}.finished_at": now,
                    "current_node_id": next_node_id,
                    "status": "running",
                },
                "$inc": {"steps_executed": 1},
            },
        )
        return result.modified_count == 1

    def finish(
        self,
        run_id: str,
        status: str,
        error: str | None = None,
        step_index: int | None = None,
        step_fields: dict[str, Any] | None = None,
        from_statuses: list[str] | None = None,
    ) -> bool:
        """Move a run to a terminal status, optionally closing the in-flight step."""
        update_set: dict[str, Any] = {"status": status, "error": error, "finished_at": utcnow()}
        if status == "succeeded":
            update_set["current_node_id"] = None
        if step_index is not None and step_fields:
            update_set.update({f"steps.{step_index}.{k}": v for k, v in step_fields.items()})
        query: dict[str, Any] = {"_id": run_id, "status": {"$nin": list(TERMINAL_STATUSES)}}
        if from_statuses:
            query["status"] = {"$in": from_statuses}
        result = self.col.update_one(query, {"$set": update_set})
        return result.modified_count == 1

    def request_cancel(self, run_id: str) -> None:
        self.col.update_one({"_id": run_id}, {"$set": {"cancel_requested": True}})

    def close_waiting_steps(self, run: dict[str, Any], status: str = "cancelled") -> None:
        updates = {}
        for idx, step in enumerate(run.get("steps") or []):
            if step.get("status") in ("waiting", "running"):
                updates[f"steps.{idx}.status"] = status
                updates[f"steps.{idx}.finished_at"] = utcnow()
        if updates:
            self.col.update_one({"_id": run["_id"]}, {"$set": updates})


class ApprovalRepository:
    def __init__(self, db: Database) -> None:
        self.col = db[APPROVALS]

    def create_if_absent(self, approval_id: str, run_id: str, node_id: str, sequence: int, message: str) -> None:
        """Deterministic id + upsert makes approval creation idempotent across crash-resumes."""
        self.col.update_one(
            {"_id": approval_id},
            {
                "$setOnInsert": {
                    "run_id": run_id,
                    "node_id": node_id,
                    "sequence": sequence,
                    "message": message,
                    "status": "pending",
                    "decided_by": None,
                    "decided_at": None,
                    "created_at": utcnow(),
                }
            },
            upsert=True,
        )

    def get(self, approval_id: str) -> dict[str, Any] | None:
        return self.col.find_one({"_id": approval_id})

    def list(self, status: str | None) -> list[dict[str, Any]]:
        query = {"status": status} if status else {}
        return list(self.col.find(query).sort("created_at", DESCENDING))

    def decide(self, approval_id: str, decision: str, decided_by: str) -> dict[str, Any] | None:
        """Atomically move pending -> approved/rejected. None if it was not pending."""
        return self.col.find_one_and_update(
            {"_id": approval_id, "status": "pending"},
            {"$set": {"status": decision, "decided_by": decided_by, "decided_at": utcnow()}},
            return_document=ReturnDocument.AFTER,
        )

    def has_approved(self, run_id: str) -> bool:
        """The engine's approval gate: a data query, never a prompt instruction."""
        return self.col.count_documents({"run_id": run_id, "status": "approved"}, limit=1) > 0

    def close_pending_for_run(self, run_id: str, decided_by: str = "system:cancel") -> None:
        self.col.update_many(
            {"run_id": run_id, "status": "pending"},
            {"$set": {"status": "cancelled", "decided_by": decided_by, "decided_at": utcnow()}},
        )

    def count_pending(self) -> int:
        return self.col.count_documents({"status": "pending"})


class QueueRepository:
    """Durable work queue backed by the ``queue_jobs`` collection (one job per run)."""

    def __init__(self, db: Database) -> None:
        self.col = db[QUEUE_JOBS]

    def enqueue(self, run_id: str, available_at: datetime | None = None) -> None:
        now = utcnow()
        self.col.update_one(
            {"_id": run_id},
            {
                "$set": {
                    "status": "pending",
                    "available_at": available_at or now,
                    "lease_owner": None,
                    "lease_expires_at": None,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now, "attempts": 0},
            },
            upsert=True,
        )

    def claim(self, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        """Atomically lease the oldest due job (findAndModify is atomic per document)."""
        now = utcnow()
        return self.col.find_one_and_update(
            {"status": "pending", "available_at": {"$lte": now}},
            {
                "$set": {
                    "status": "leased",
                    "lease_owner": worker_id,
                    "lease_expires_at": now + timedelta(seconds=lease_seconds),
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("available_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    def reclaim_expired(self) -> int:
        """Crash recovery: leases whose owner stopped heart-beating become pending again."""
        now = utcnow()
        result = self.col.update_many(
            {"status": "leased", "lease_expires_at": {"$lt": now}},
            {"$set": {"status": "pending", "lease_owner": None, "lease_expires_at": None, "updated_at": now}},
        )
        return int(result.modified_count)

    def renew(self, run_id: str, worker_id: str, lease_seconds: int) -> bool:
        now = utcnow()
        result = self.col.update_one(
            {"_id": run_id, "status": "leased", "lease_owner": worker_id},
            {"$set": {"lease_expires_at": now + timedelta(seconds=lease_seconds), "updated_at": now}},
        )
        return result.modified_count == 1

    def release(self, run_id: str, worker_id: str, available_at: datetime | None = None) -> bool:
        """Finish (``available_at=None``) or reschedule a job the worker still owns."""
        now = utcnow()
        if available_at is None:
            update = {"status": "done", "lease_owner": None, "lease_expires_at": None, "updated_at": now}
        else:
            update = {
                "status": "pending",
                "available_at": available_at,
                "lease_owner": None,
                "lease_expires_at": None,
                "updated_at": now,
            }
        result = self.col.update_one(
            {"_id": run_id, "status": "leased", "lease_owner": worker_id},
            {"$set": update},
        )
        return result.modified_count == 1

    def wake(self, run_id: str) -> None:
        """Make a pending (e.g. delayed) job due now - used by cancellation."""
        self.col.update_one({"_id": run_id, "status": "pending"}, {"$set": {"available_at": utcnow()}})

    def complete_if_pending(self, run_id: str) -> None:
        self.col.update_one({"_id": run_id, "status": "pending"}, {"$set": {"status": "done", "updated_at": utcnow()}})

    def count_pending(self) -> int:
        return self.col.count_documents({"status": "pending"})


class ScheduleRepository:
    def __init__(self, db: Database) -> None:
        self.col = db[SCHEDULES]

    def upsert_for_workflow(self, workflow_id: str, cron: str, next_fire_at: datetime) -> None:
        self.col.update_one(
            {"workflow_id": workflow_id},
            {
                "$set": {"cron": cron, "next_fire_at": next_fire_at, "enabled": True},
                "$setOnInsert": {"_id": f"sch_{workflow_id}", "created_at": utcnow()},
            },
            upsert=True,
        )

    def due(self, now: datetime) -> list[dict[str, Any]]:
        return list(self.col.find({"enabled": True, "next_fire_at": {"$lte": now}}))

    def advance(self, schedule_id: str, expected_next: datetime, new_next: datetime) -> bool:
        """Compare-and-set so two workers never fire the same tick twice."""
        result = self.col.update_one(
            {"_id": schedule_id, "next_fire_at": expected_next},
            {"$set": {"next_fire_at": new_next}},
        )
        return result.modified_count == 1


class Repositories:
    """Facade bundling all repositories over one database handle."""

    def __init__(self, db: Database | None = None) -> None:
        database = db if db is not None else get_db()
        self.workflows = WorkflowRepository(database)
        self.runs = RunRepository(database)
        self.approvals = ApprovalRepository(database)
        self.queue = QueueRepository(database)
        self.schedules = ScheduleRepository(database)


def get_repos() -> Repositories:
    """FastAPI dependency / helper returning repositories over the shared DB."""
    return Repositories()

