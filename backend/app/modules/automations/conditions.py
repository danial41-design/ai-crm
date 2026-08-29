"""Condition evaluation for automation triggers.

Deliberately a small, closed expression language over the event payload: no eval, no
arbitrary attribute access, no database reads. An unknown operator is an error rather
than a silent "no match", so a broken automation is visible instead of quietly inert.
"""

from __future__ import annotations

from typing import Any


class InvalidCondition(ValueError):
    """The stored condition tree is not something this engine can evaluate."""


MISSING = object()


def resolve(payload: dict[str, Any], path: str) -> Any:
    current: Any = payload
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return MISSING
    return current


def _compare(op: str, actual: Any, expected: Any) -> bool:
    if op == "is_null":
        return actual is MISSING or actual is None
    if op == "not_null":
        return actual is not MISSING and actual is not None
    if actual is MISSING or actual is None:
        # An absent or null field simply does not match; it is not a configuration error.
        return False
    if op == "eq":
        return bool(actual == expected)
    if op == "ne":
        return bool(actual != expected)
    if op == "in":
        return isinstance(expected, list) and actual in expected
    if op == "not_in":
        return isinstance(expected, list) and actual not in expected
    if op == "contains":
        return expected is not None and str(expected).lower() in str(actual).lower()
    if op in {"gt", "gte", "lt", "lte"}:
        try:
            left, right = float(actual), float(expected)
        except (TypeError, ValueError) as exc:
            raise InvalidCondition(f"Operator '{op}' needs numeric operands") from exc
        return {
            "gt": left > right,
            "gte": left >= right,
            "lt": left < right,
            "lte": left <= right,
        }[op]
    raise InvalidCondition(f"Unknown operator '{op}'")


def _evaluate_leaf(node: dict[str, Any], payload: dict[str, Any]) -> bool:
    field = node.get("field")
    op = node.get("op")
    if not isinstance(field, str) or not isinstance(op, str):
        raise InvalidCondition("A condition needs a string 'field' and 'op'")
    return _compare(op, resolve(payload, field), node.get("value"))


def evaluate(conditions: dict[str, Any] | None, payload: dict[str, Any]) -> bool:
    """An empty condition tree always matches."""
    if not conditions:
        return True
    if "all" in conditions and "any" in conditions:
        raise InvalidCondition("A condition group cannot be both 'all' and 'any'")
    for key, combine in (("all", all), ("any", any)):
        if key in conditions:
            branches = conditions[key]
            if not isinstance(branches, list):
                raise InvalidCondition(f"'{key}' must be a list of conditions")
            if not branches:
                return True
            return combine(evaluate(branch, payload) for branch in branches)
    if "not" in conditions:
        inner = conditions["not"]
        if not isinstance(inner, dict):
            raise InvalidCondition("'not' must wrap a single condition")
        return not evaluate(inner, payload)
    return _evaluate_leaf(conditions, payload)
