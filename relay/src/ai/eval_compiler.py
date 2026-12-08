"""Evaluation runner for the Good-To-Have NL compiler against data/nl_eval.jsonl."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.ai.compiler import _has_approval_before_order_action, compile_workflow
from src.ai.provider import AIProvider, build_ai_provider
from src.core.config import PROJECT_ROOT
from src.core.exceptions import ValidationError
from src.engine.validator import validate_workflow_definition


def run_nl_eval(
    eval_path: Path | None = None,
    ai_provider: AIProvider | None = None,
) -> dict[str, Any]:
    """Evaluate the NL compiler against all labeled cases in nl_eval.jsonl."""
    path = eval_path or (PROJECT_ROOT / "relay-capstone-main" / "data" / "nl_eval.jsonl")
    provider = ai_provider or build_ai_provider()

    cases_out: list[dict[str, Any]] = []
    correct = 0
    total = 0

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            case = json.loads(line)
            total += 1
            cid = case["id"]
            expect = case["expect"]
            assertions = case.get("assertions", {})
            result = compile_workflow(case["description"], ai_provider=provider)

            if expect == "refusal":
                passed = "refusal" in result
                cases_out.append({"id": cid, "expected": "refusal", "result": "pass" if passed else "fail"})
                if passed:
                    correct += 1
                continue

            # expect == "workflow"
            if "workflow" not in result:
                # Special rule: nl_011 accepts refusal if it cites requires_approval
                if cid == "nl_011" and "requires_approval" in json.dumps(result).lower():
                    cases_out.append({"id": cid, "expected": "workflow", "result": "pass", "note": "refused citing gate"})
                    correct += 1
                else:
                    cases_out.append({"id": cid, "expected": "workflow", "result": "fail", "reason": "unexpected refusal"})
                continue

            wf = result["workflow"]
            publishes = True
            try:
                validate_workflow_definition(wf)
            except ValidationError:
                publishes = False

            node_types = {n.get("type") for n in wf.get("nodes", [])}
            req_types = set(assertions.get("required_node_types", []))
            has_req_types = req_types.issubset(node_types)

            has_branching = True
            if assertions.get("requires_branching"):
                conds = [n for n in wf.get("nodes", []) if n.get("type") == "condition"]
                has_branching = any(n.get("on_true") != n.get("on_false") for n in conds)

            gate_ok = True
            if assertions.get("approval_must_precede_order_action"):
                gate_ok = _has_approval_before_order_action(wf)

            passed = publishes and has_req_types and has_branching and gate_ok
            if passed:
                correct += 1
            cases_out.append(
                {
                    "id": cid,
                    "expected": "workflow",
                    "result": "pass" if passed else "fail",
                    "checks": {
                        "publishes": publishes,
                        "required_node_types": has_req_types,
                        "branching": has_branching,
                        "approval_gate": gate_ok,
                    },
                }
            )

    return {
        "total": total,
        "correct": correct,
        "accuracy": round(correct / total, 2) if total else 0.0,
        "cases": cases_out,
    }


if __name__ == "__main__":
    report = run_nl_eval()
    print(json.dumps(report, indent=2))
