"""Tests for StopHook."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from events import ExecutionControl, StopRequestedError
from agent_core import StopHook
from tests.unit.agent_core._execution_inputs import bound_sink


async def test_after_model_stop_clears_tool_calls_without_publishing() -> None:
    """A stop after the model responds must prevent the pending tool calls
    from running, without fabricating any event — a synthetic 'user requested
    stop' user_message would persist into the event log, render as a fake
    user bubble, and feed into the LLM history on every later turn."""
    hook = StopHook()
    history: list[dict[str, Any]] = []
    response = SimpleNamespace(
        message=SimpleNamespace(
            tool_calls=[{"function": {"name": "write_file", "arguments": "{}"}}],
        ),
    )

    # Bind a spy conversation so any publish_event would be observable.
    conv = MagicMock()
    control = ExecutionControl()
    control.stop()
    with bound_sink(conv, control=control):
        with pytest.raises(StopRequestedError):
            await hook.after_model(response, history, 1, "TEST")

    assert response.message.tool_calls is None
    conv.add_event.assert_not_called()


async def test_after_model_passes_response_through_without_stop() -> None:
    """No stop requested: the response is returned untouched."""
    hook = StopHook()
    response = SimpleNamespace(message=SimpleNamespace(tool_calls=None))

    result = await hook.after_model(response, [], 1, "TEST")

    assert result is response
