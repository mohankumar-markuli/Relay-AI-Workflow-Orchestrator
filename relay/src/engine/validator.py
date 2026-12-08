"""Workflow definition validator against the canonical node_catalog.json."""

from __future__ import annotations

from typing import Any

import jsonschema
from croniter import croniter

from src.core.exceptions import ValidationError
from src.engine.catalog import get_node_spec, get_trigger_spec, load_catalog


def validate_workflow_definition(definition: dict[str, Any], catalog: dict[str, Any] | None = None) -> None:
    """Validate a workflow definition against the node & trigger catalog.

    Raises ValidationError with a distinct `code` and descriptive `message` on failure.
    Backward jumps (loops) are explicitly allowed.
    """
    cat = catalog or load_catalog()

    if not isinstance(definition, dict):
        raise ValidationError("Workflow definition must be a JSON object.", code="invalid_definition")

    for req_field in ("id", "name", "trigger", "entry", "nodes"):
        if not definition.get(req_field):
            raise ValidationError(
                f"Workflow definition is missing required field '{req_field}'.",
                code="missing_workflow_field",
            )

    # Validate trigger
    trigger = definition["trigger"]
    if not isinstance(trigger, dict) or not trigger.get("type"):
        raise ValidationError("Trigger must be an object with a 'type' field.", code="invalid_trigger")

    trig_type = trigger["type"]
    trig_spec = get_trigger_spec(trig_type, cat)
    if trig_spec is None:
        raise ValidationError(
            f"Unknown trigger type '{trig_type}'.",
            code="unknown_trigger_type",
        )

    for cfg_key, cfg_spec in trig_spec.get("config", {}).items():
        if cfg_spec.get("required") and not trigger.get(cfg_key):
            raise ValidationError(
                f"Trigger of type '{trig_type}' is missing required config '{cfg_key}'.",
                code="missing_trigger_config",
            )

    if trig_type == "schedule" and trigger.get("cron"):
        if not croniter.is_valid(str(trigger["cron"])):
            raise ValidationError(
                f"Invalid cron expression '{trigger['cron']}'.",
                code="invalid_cron_expression",
            )

    # Validate limits if provided
    limits = definition.get("limits", {})
    if limits is not None:
        if not isinstance(limits, dict):
            raise ValidationError("'limits' must be an object.", code="invalid_limits")
        max_steps = limits.get("max_steps")
        if max_steps is not None and (not isinstance(max_steps, int) or max_steps <= 0):
            raise ValidationError("'limits.max_steps' must be a positive integer.", code="invalid_limits")

    # Validate nodes
    nodes = definition["nodes"]
    if not isinstance(nodes, list) or len(nodes) == 0:
        raise ValidationError("Workflow must contain at least one node.", code="empty_nodes")

    node_ids: set[str] = set()
    for idx, node in enumerate(nodes):
        if not isinstance(node, dict) or not node.get("id"):
            raise ValidationError(f"Node at index {idx} is missing an 'id'.", code="invalid_node")
        nid = node["id"]
        if nid in node_ids:
            raise ValidationError(f"Duplicate node id '{nid}'.", code="duplicate_node_id")
        node_ids.add(nid)

    # Validate entry exists
    entry = definition["entry"]
    if entry not in node_ids:
        raise ValidationError(
            f"Workflow entry '{entry}' does not match any node id.",
            code="invalid_entry",
        )

    # Validate each node against catalog and check edge references
    for node in nodes:
        nid = node["id"]
        ntype = node.get("type")
        if not ntype:
            raise ValidationError(f"Node '{nid}' is missing 'type'.", code="missing_node_type")

        spec = get_node_spec(ntype, cat)
        if spec is None:
            raise ValidationError(
                f"Node '{nid}' has unknown type '{ntype}'.",
                code="unknown_node_type",
            )

        params = node.get("params")
        if params is None or not isinstance(params, dict):
            raise ValidationError(
                f"Node '{nid}' must have a 'params' object.",
                code="missing_params",
            )

        spec_params = spec.get("params", {})
        for p_name, p_spec in spec_params.items():
            if p_spec.get("required") and (p_name not in params or params[p_name] is None or params[p_name] == ""):
                raise ValidationError(
                    f"Node '{nid}' (type '{ntype}') is missing required param '{p_name}'.",
                    code="missing_required_param",
                )
            if p_name in params and params[p_name] is not None and "enum" in p_spec:
                if params[p_name] not in p_spec["enum"]:
                    raise ValidationError(
                        f"Node '{nid}' param '{p_name}' has invalid value '{params[p_name]}'; "
                        f"expected one of {p_spec['enum']}.",
                        code="invalid_param_value",
                    )

        if ntype == "ai":
            schema = params.get("output_schema")
            if not isinstance(schema, dict):
                raise ValidationError(
                    f"AI node '{nid}' param 'output_schema' must be a JSON Schema object.",
                    code="invalid_output_schema",
                )
            try:
                jsonschema.Draft202012Validator.check_schema(schema)
            except jsonschema.SchemaError as exc:
                raise ValidationError(
                    f"AI node '{nid}' has invalid 'output_schema': {exc.message}",
                    code="invalid_output_schema",
                ) from exc

        # Edge validation
        if ntype == "condition":
            for branch in ("on_true", "on_false"):
                target = node.get(branch)
                if target is not None and target not in node_ids:
                    raise ValidationError(
                        f"Condition node '{nid}' branch '{branch}' points to nonexistent node '{target}'.",
                        code="invalid_reference",
                    )
        else:
            target = node.get("next")
            if target is not None and target not in node_ids:
                raise ValidationError(
                    f"Node '{nid}' 'next' points to nonexistent node '{target}'.",
                    code="invalid_reference",
                )
