"""Strict template resolution for {{trigger.body.x}} and {{nodes.id.output.y}}."""

from __future__ import annotations

import re
from typing import Any

from src.core.exceptions import TemplateResolutionError

_TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
_FULL_EXPR_RE = re.compile(r"^\s*\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}\s*$")


def _lookup_path(path: str, context: dict[str, Any]) -> Any:
    """Resolve a dotted path against the execution context."""
    parts = path.split(".")
    current: Any = context
    traversed: list[str] = []

    for part in parts:
        traversed.append(part)
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list):
            try:
                idx = int(part)
                current = current[idx]
            except (ValueError, IndexError) as exc:
                raise TemplateResolutionError(
                    f"Unresolvable template path '{{{{{path}}}}}' at '{'.'.join(traversed)}'."
                ) from exc
        else:
            raise TemplateResolutionError(
                f"Unresolvable template path '{{{{{path}}}}}' at '{'.'.join(traversed)}'."
            )
    return current


def resolve_value(value: Any, context: dict[str, Any]) -> Any:
    """Recursively resolve template expressions in strings, dicts, and lists."""
    if isinstance(value, str):
        full_match = _FULL_EXPR_RE.match(value)
        if full_match:
            return _lookup_path(full_match.group(1), context)

        def _replace(match: re.Match[str]) -> str:
            resolved = _lookup_path(match.group(1), context)
            if resolved is None:
                return "null"
            return str(resolved)

        return _TEMPLATE_RE.sub(_replace, value)

    if isinstance(value, dict):
        return {k: resolve_value(v, context) for k, v in value.items()}

    if isinstance(value, list):
        return [resolve_value(item, context) for item in value]

    return value
