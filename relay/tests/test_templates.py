"""Unit tests for strict template resolution."""

from __future__ import annotations

import pytest

from src.core.exceptions import TemplateResolutionError
from src.engine.templates import resolve_value


def test_resolves_nested_trigger_and_node_outputs() -> None:
    ctx = {
        "trigger": {"body": {"order_id": "ord_2001", "amount_usd": 250}},
        "nodes": {"classify": {"output": {"category": "refund_request", "priority": "high"}}},
    }
    params = {
        "subject": "Order {{trigger.body.order_id}}",
        "amount": "{{trigger.body.amount_usd}}",
        "nested": {"msg": "Category={{nodes.classify.output.category}}"},
        "items": ["{{nodes.classify.output.priority}}"],
    }
    resolved = resolve_value(params, ctx)
    assert resolved["subject"] == "Order ord_2001"
    assert resolved["amount"] == 250
    assert resolved["nested"]["msg"] == "Category=refund_request"
    assert resolved["items"] == ["high"]


def test_unresolvable_path_raises_error() -> None:
    ctx = {"trigger": {"body": {"order_id": "ord_1"}}, "nodes": {}}
    with pytest.raises(TemplateResolutionError):
        resolve_value("Hello {{trigger.body.missing_field}}", ctx)
