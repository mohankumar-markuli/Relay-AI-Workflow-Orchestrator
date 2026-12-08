"""Node and trigger catalog loader from relay-capstone-main/data/node_catalog.json."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.core.config import get_settings


@lru_cache(maxsize=1)
def load_catalog(catalog_path: Path | None = None) -> dict[str, Any]:
    """Load and return the canonical node & trigger catalog."""
    path = catalog_path or get_settings().catalog_path
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def get_node_spec(node_type: str, catalog: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Look up a node specification by type."""
    cat = catalog or load_catalog()
    for node in cat.get("nodes", []):
        if node.get("type") == node_type:
            return node
    return None


def get_trigger_spec(trigger_type: str, catalog: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Look up a trigger specification by type."""
    cat = catalog or load_catalog()
    for trig in cat.get("triggers", []):
        if trig.get("type") == trigger_type:
            return trig
    return None
