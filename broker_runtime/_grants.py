"""Exact operation grants read from a broker's environment."""

from __future__ import annotations

import json

from integration_catalog import OperationGrants


def operation_grants_from_env(raw: str) -> OperationGrants:
    """Parse and validate exact grants from a broker environment value."""
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("OPERATION_GRANTS must be a JSON array") from exc
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError("OPERATION_GRANTS must be a JSON array of strings")
    return frozenset(value)
