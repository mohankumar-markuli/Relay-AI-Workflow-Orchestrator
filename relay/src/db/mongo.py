"""MongoDB client management and index creation.

A single `MongoClient` is shared per process (it is thread-safe and pools
connections). The special URI ``mongomock://`` swaps in an in-memory fake for
unit/integration tests that run the API and the worker in one process.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from src.core.config import get_settings

# Collection names (single source of truth)
WORKFLOWS = "workflows"
RUNS = "runs"
APPROVALS = "approvals"
QUEUE_JOBS = "queue_jobs"
SCHEDULES = "schedules"

_client: Any = None
_db: Database | None = None
_lock = threading.Lock()


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    """Normalise datetimes read back from MongoDB (naive values are UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _build_client(uri: str) -> Any:
    settings = get_settings()
    if uri.startswith("mongomock://"):
        import mongomock

        return mongomock.MongoClient(tz_aware=True)
    return MongoClient(
        uri,
        tz_aware=True,
        serverSelectionTimeoutMS=settings.mongodb_timeout_ms,
        connectTimeoutMS=settings.mongodb_timeout_ms,
        socketTimeoutMS=max(settings.mongodb_timeout_ms * 4, 20000),
        retryWrites=True,
        appname="relay-orchestrator",
    )


def ensure_indexes(db: Database) -> None:
    """Create the indexes the engine and API rely on. Idempotent."""
    db[WORKFLOWS].create_index([("status", ASCENDING)])
    db[WORKFLOWS].create_index([("created_at", DESCENDING)])

    db[RUNS].create_index([("workflow_id", ASCENDING), ("created_at", DESCENDING)])
    db[RUNS].create_index([("status", ASCENDING), ("created_at", DESCENDING)])

    db[APPROVALS].create_index([("status", ASCENDING), ("created_at", DESCENDING)])
    db[APPROVALS].create_index([("run_id", ASCENDING)])

    # Queue: the claim query filters on status + available_at and sorts by available_at.
    db[QUEUE_JOBS].create_index([("status", ASCENDING), ("available_at", ASCENDING)])
    db[QUEUE_JOBS].create_index([("status", ASCENDING), ("lease_expires_at", ASCENDING)])

    db[SCHEDULES].create_index([("enabled", ASCENDING), ("next_fire_at", ASCENDING)])
    db[SCHEDULES].create_index([("workflow_id", ASCENDING)], unique=True)


def init_db(uri: str | None = None, db_name: str | None = None) -> Database:
    """Initialise (or re-initialise) the process-wide database handle."""
    global _client, _db
    settings = get_settings()
    with _lock:
        if _client is not None:
            try:
                _client.close()
            except Exception:  # pragma: no cover - best effort
                pass
        _client = _build_client(uri or settings.mongodb_uri)
        _db = _client[db_name or settings.mongodb_db]
        ensure_indexes(_db)
    return _db


def get_db() -> Database:
    """Return the shared database handle, initialising lazily."""
    if _db is None:
        return init_db()
    return _db


def ping() -> bool:
    """Return True when the database answers a ping."""
    try:
        get_db().command("ping")
        return True
    except Exception:
        return False
