"""Tests for StopHook."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from events import ExecutionControl, StopRequestedError
from agent_core import StopHook


async def test_after_model_stop_clears_tool_calls_without_publishing() -> None:
    """A stop after the model responds must prevent the pending tool calls
    from running, without fabricating any event — a synthetic 'user requested
    stop' user_message would persist into the event log, render as a fake
    user bubble, and feed into the LLM history on every later turn."""
    control = ExecutionControl()
    control.stop()
    hook = StopHook(control)
    history: list[dict[str, Any]] = []
    response = SimpleNamespace(
        message=SimpleNamespace(
            tool_calls=[{"function": {"name": "write_file", "arguments": "{}"}}],
        ),
    )

    with pytest.raises(StopRequestedError):
        await hook.after_model(response, history, 1, "TEST")

    assert response.message.tool_calls is None


async def test_after_model_passes_response_through_without_stop() -> None:
    """No stop requested: the response is returned untouched."""
    hook = StopHook(ExecutionControl())
    response = SimpleNamespace(message=SimpleNamespace(tool_calls=None))

    result = await hook.after_model(response, [], 1, "TEST")

    assert result is response
