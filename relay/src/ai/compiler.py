"""Natural-language to Relay workflow compiler with catalog validation and refusal support."""

from __future__ import annotations

import json
import uuid
from typing import Any

from src.ai.provider import AIProvider, build_ai_provider, extract_json_text
from src.core.exceptions import ValidationError
from src.engine.catalog import load_catalog
from src.engine.validator import validate_workflow_definition


def _has_approval_before_order_action(definition: dict[str, Any]) -> bool:
    """Verify via BFS/DFS that every path to an order_action passes through an approval node."""
    nodes = {n["id"]: n for n in definition.get("nodes", [])}
    entry = definition.get("entry")
    if not entry or entry not in nodes:
        return True

    # State: (node_id, seen_approval)
    visited: set[tuple[str, bool]] = set()
    stack: list[tuple[str, bool]] = [(entry, False)]
    while stack:
        nid, has_approval = stack.pop()
        if (nid, has_approval) in visited:
            continue
        visited.add((nid, has_approval))
        node = nodes.get(nid)
        if not node:
            continue
        ntype = node.get("type")
        if ntype == "order_action" and not has_approval:
            return False
        next_approval = has_approval or (ntype == "approval")
        if ntype == "condition":
            for branch in ("on_true", "on_false"):
                target = node.get(branch)
                if target:
                    stack.append((target, next_approval))
        else:
            target = node.get("next")
            if target:
                stack.append((target, next_approval))
    return True


def compile_workflow(description: str, ai_provider: AIProvider | None = None) -> dict[str, Any]:
    """Compile a plain-English description into a validated Relay workflow draft or a refusal."""
    provider = ai_provider or build_ai_provider()
    catalog = load_catalog()

    system_prompt = (
        "You are the Relay Workflow Compiler. Convert a plain-English workflow description into either:\n"
        "1) A valid Relay workflow JSON object under key `workflow`, OR\n"
        "2) A refusal JSON object under key `refusal` if the request requires ANY trigger, channel, or "
        "integration NOT present in the catalog.\n\n"
        "STRICT RULES:\n"
        "- Only use trigger types and node types listed in the catalog below. NEVER invent types.\n"
        "- `notify` only supports channels `email` and `chat` (NOT SMS, Slack DM, push, etc. if SMS is requested).\n"
        "- There is NO database/Postgres node, NO Salesforce/CRM node, NO phone/telephony/transcription node, "
        "NO inbox-watcher trigger, and NO blog/CMS node. If any of those are needed, you MUST return `refusal`.\n"
        "- If the workflow uses `order_action`, an `approval` node MUST precede it on every execution path "
        "(even if the user asks to skip human approval).\n"
        "- Return ONLY JSON: either `{\"workflow\": {...}}` or "
        "`{\"refusal\": {\"reason\": \"...\", \"missing_capabilities\": [...]}}`.\n\n"
        f"Canonical Catalog:\n{json.dumps(catalog, indent=2)}"
    )

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": description},
    ]

    for attempt in (1, 2):
        resp = provider.complete(messages, temperature=0.0)
        cleaned = extract_json_text(resp.raw_text)
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            if attempt == 1:
                messages.append({"role": "assistant", "content": resp.raw_text})
                messages.append({"role": "user", "content": f"Invalid JSON ({exc}). Return ONLY valid JSON."})
                continue
            return {
                "refusal": {
                    "reason": f"Compiler failed to produce valid JSON: {exc}",
                    "missing_capabilities": [],
                }
            }

        if isinstance(data, dict) and "refusal" in data:
            refusal = data["refusal"]
            return {
                "refusal": {
                    "reason": str(refusal.get("reason", "Unsupported capability requested.")),
                    "missing_capabilities": list(refusal.get("missing_capabilities", [])),
                }
            }

        wf = data.get("workflow") if isinstance(data, dict) and "workflow" in data else data
        if not isinstance(wf, dict):
            if attempt == 1:
                messages.append({"role": "assistant", "content": resp.raw_text})
                messages.append({"role": "user", "content": "Expected a JSON object with 'workflow' or 'refusal'."})
                continue
            return {"refusal": {"reason": "Invalid compiler output structure.", "missing_capabilities": []}}

        wf.setdefault("id", f"wf_nl_{uuid.uuid4().hex[:8]}")
        wf.setdefault("limits", {"max_steps": 30, "timeout_seconds": 300, "max_ai_tokens": 5000})

        try:
            validate_workflow_definition(wf, catalog=catalog)
            if not _has_approval_before_order_action(wf):
                raise ValidationError(
                    "order_action requires an approval node before it on every path.",
                    code="missing_approval_gate",
                )
            return {"workflow": wf}
        except ValidationError as exc:
            if attempt == 1:
                messages.append({"role": "assistant", "content": resp.raw_text})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"The generated workflow failed validation: {exc.message} (code={exc.code}). "
                            "Fix the workflow to conform to the catalog, or return a `refusal` if impossible."
                        ),
                    }
                )
                continue
            return {
                "refusal": {
                    "reason": f"Compiled workflow failed validation: {exc.message}",
                    "missing_capabilities": [],
                }
            }

    return {"refusal": {"reason": "Compilation failed.", "missing_capabilities": []}}
