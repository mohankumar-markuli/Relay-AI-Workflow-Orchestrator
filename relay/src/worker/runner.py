"""Durable background worker: lease reclamation, cron ticking and job execution.

Run it as its own process (recommended):

    python -m src.worker.runner

Several workers may run concurrently; each job is leased atomically with
``findOneAndUpdate`` and expired leases are reclaimed, so a ``kill -9``'d
worker's run is picked up by the next tick of any live worker.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import uuid
from datetime import datetime

from croniter import croniter

from src.ai.provider import AIProvider
from src.core.config import get_settings
from src.db.mongo import init_db, utcnow
from src.db.repositories import Repositories
from src.db.seed import seed_workflows
from src.engine.orchestrator import process_run

logger = logging.getLogger("relay.worker")


def default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:4]}"


def tick_schedules(repos: Repositories) -> int:
    """Fire due cron schedules, creating normal runs. Returns the number fired."""
    now = utcnow()
    fired = 0
    for sched in repos.schedules.due(now):
        new_next = croniter(sched["cron"], now).get_next(datetime)
        if not repos.schedules.advance(sched["_id"], sched["next_fire_at"], new_next):
            continue  # another worker fired this tick
        wf = repos.workflows.get(sched["workflow_id"])
        if wf is None or wf.get("status") != "published":
            continue
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        repos.runs.create(run_id, wf, "schedule", {"scheduled_at": now.isoformat()})
        repos.queue.enqueue(run_id)
        fired += 1
    return fired


def run_once(
    worker_id: str | None = None,
    ai_provider: AIProvider | None = None,
    repos: Repositories | None = None,
) -> bool:
    """Process at most one due job. Returns True when a job was processed."""
    settings = get_settings()
    repos = repos or Repositories()
    wid = worker_id or default_worker_id()

    reclaimed = repos.queue.reclaim_expired()
    if reclaimed:
        logger.warning("Reclaimed %d expired lease(s) from crashed worker(s).", reclaimed)
    tick_schedules(repos)

    job = repos.queue.claim(wid, settings.worker_lease_seconds)
    if job is None:
        return False

    logger.info("worker %s leased run %s (attempt %s)", wid, job["_id"], job.get("attempts"))
    process_run(repos, job["_id"], wid, ai_provider=ai_provider)
    return True


def run_worker_loop(stop_event: threading.Event | None = None) -> None:
    """Poll the durable queue until interrupted (SIGINT/SIGTERM or stop_event)."""
    settings = get_settings()
    init_db()
    repos = Repositories()
    seed_workflows(repos)

    worker_id = default_worker_id()
    logger.info(
        "Relay worker %s started (poll=%.2fs, lease=%ds).",
        worker_id,
        settings.worker_poll_interval_seconds,
        settings.worker_lease_seconds,
    )

    running = True

    def _handle_signal(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    if stop_event is None:
        try:
            signal.signal(signal.SIGINT, _handle_signal)
            signal.signal(signal.SIGTERM, _handle_signal)
        except ValueError:
            pass  # not in the main thread

    while running and not (stop_event is not None and stop_event.is_set()):
        try:
            if not run_once(worker_id=worker_id, repos=repos):
                time.sleep(settings.worker_poll_interval_seconds)
        except Exception:
            logger.exception("Worker loop error; continuing after a short pause.")
            time.sleep(max(settings.worker_poll_interval_seconds, 1.0))

    logger.info("Relay worker %s stopped.", worker_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    run_worker_loop()
