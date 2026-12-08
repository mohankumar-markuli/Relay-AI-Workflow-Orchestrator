"""Unit tests for workflow publish validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core.exceptions import ValidationError
from src.engine.validator import validate_workflow_definition


def test_seed_workflows_are_valid() -> None:
    seed_path = Path(__file__).resolve().parents[1] / "relay-capstone-main" / "data" / "seed_workflows.json"
    seeds = json.loads(seed_path.read_text(encoding="utf-8"))["workflows"]
    for wf in seeds:
        validate_workflow_definition(wf)


def test_rejects_unknown_node_type() -> None:
    bad = {
        "id": "wf_bad_type",
        "name": "Bad Type",
        "trigger": {"type": "manual"},
        "entry": "n1",
        "nodes": [{"id": "n1", "type": "teleport", "params": {}, "next": None}],
    }
    with pytest.raises(ValidationError) as exc_info:
        validate_workflow_definition(bad)
    assert exc_info.value.code == "unknown_node_type"


def test_rejects_missing_required_param() -> None:
    bad = {
        "id": "wf_bad_param",
        "name": "Bad Param",
        "trigger": {"type": "manual"},
        "entry": "n1",
        "nodes": [{"id": "n1", "type": "notify", "params": {"channel": "chat"}, "next": None}],
    }
    with pytest.raises(ValidationError) as exc_info:
        validate_workflow_definition(bad)
    assert exc_info.value.code == "missing_required_param"


def test_rejects_nonexistent_node_reference() -> None:
    bad = {
        "id": "wf_bad_ref",
        "name": "Bad Ref",
        "trigger": {"type": "manual"},
        "entry": "n1",
        "nodes": [{"id": "n1", "type": "delay", "params": {"seconds": 1}, "next": "ghost"}],
    }
    with pytest.raises(ValidationError) as exc_info:
        validate_workflow_definition(bad)
    assert exc_info.value.code == "invalid_reference"


def test_rejects_invalid_entry() -> None:
    bad = {
        "id": "wf_bad_entry",
        "name": "Bad Entry",
        "trigger": {"type": "manual"},
        "entry": "missing_entry",
        "nodes": [{"id": "n1", "type": "delay", "params": {"seconds": 1}, "next": None}],
    }
    with pytest.raises(ValidationError) as exc_info:
        validate_workflow_definition(bad)
    assert exc_info.value.code == "invalid_entry"


def test_allows_backward_jump_loops() -> None:
    loop_wf = {
        "id": "wf_loop",
        "name": "Loop",
        "trigger": {"type": "manual"},
        "entry": "wait",
        "limits": {"max_steps": 10},
        "nodes": [
            {"id": "wait", "type": "delay", "params": {"seconds": 1}, "next": "check"},
            {
                "id": "check",
                "type": "condition",
                "params": {"left": "1", "op": "equals", "right": "2"},
                "on_true": None,
                "on_false": "wait",
            },
        ],
    }
    validate_workflow_definition(loop_wf)
