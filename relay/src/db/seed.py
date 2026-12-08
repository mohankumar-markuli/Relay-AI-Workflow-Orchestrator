"""Seed workflow loader for initial startup (idempotent)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from croniter import croniter

from src.core.config import get_settings
from src.db.mongo import utcnow
from src.db.repositories import Repositories


def seed_workflows(repos: Repositories | None = None, seed_path: Path | None = None) -> int:
    """Insert seed workflows as Published when absent. Returns the number inserted."""
    repos = repos or Repositories()
    path = seed_path or get_settings().seed_workflows_path
    if not path.exists():
        return 0

    data = json.loads(path.read_text(encoding="utf-8"))
    inserted = 0
    for wf in data.get("workflows", []):
        if repos.workflows.insert_if_absent(wf, status="published"):
            inserted += 1
            trigger = wf.get("trigger") or {}
            if trigger.get("type") == "schedule" and trigger.get("cron"):
                next_fire = croniter(trigger["cron"], utcnow()).get_next(datetime)
                repos.schedules.upsert_for_workflow(wf["id"], trigger["cron"], next_fire)
    return inserted
