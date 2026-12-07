"""Tests for the short argument summary published with each tool call."""

from __future__ import annotations

from typing import Any

import pytest

from tests.unit.agent_core._execution_inputs import call_tool_sync


def summarize_arguments(arguments: dict[str, Any]) -> dict[str, str] | None:
    def tool(**kwargs: Any) -> str:
        return "ok"

    call, _result = call_tool_sync(tool, arguments)
    return call.arguments


@pytest.mark.unit
def test_string_values_pass_through():
    out = summarize_arguments({"filename": "src/app.py"})
    assert out == {"filename": "src/app.py"}


@pytest.mark.unit
def test_non_string_values_are_json_stringified():
    out = summarize_arguments({"count": 3, "deep": True, "opts": {"a": 1}})
    assert out == {"count": "3", "deep": "true", "opts": '{"a": 1}'}


@pytest.mark.unit
def test_long_values_are_truncated():
    out = summarize_arguments({"content": "x" * 5000})
    assert len(out["content"]) == 64
    assert out["content"].endswith("…")


@pytest.mark.unit
def test_whitespace_is_collapsed_to_one_line():
    out = summarize_arguments({"content": "line one\n\n  line two\ttabbed"})
    assert out["content"] == "line one line two tabbed"


@pytest.mark.unit
def test_empty_arguments_publish_no_summary():
    assert summarize_arguments({}) is None
