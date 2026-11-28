"""Tests for NudgeHook event emission."""

from __future__ import annotations

from typing import Any

import pytest

from events import ExecutionControl, UserMessagePayload
from agent_core import NudgeHook
from tests.recording_sink import RecordingSink


class _FakeHistory:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    def append(self, msg: dict[str, Any]) -> None:
        self.messages.append(msg)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_nudge_hook_publishes_user_message_event_when_nudges_present():
    control = ExecutionControl()
    sink = RecordingSink()
    hook = NudgeHook(control, sink.add_event)
    control.nudge("first nudge")
    control.nudge("second nudge")

    await hook.before_model(_FakeHistory(), iteration=1, agent_name="Test")

    nudge_events = [e.payload for e in sink.events if isinstance(e.payload, UserMessagePayload)]
    assert [event.content for event in nudge_events] == ["first nudge", "second nudge"]
    assert nudge_events[0].attachments == []
    assert control.nudges == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_nudge_hook_emits_nothing_when_queue_empty():
    sink = RecordingSink()
    history = _FakeHistory()
    hook = NudgeHook(ExecutionControl(), sink.add_event)

    await hook.before_model(history, iteration=1, agent_name="Test")

    assert sink.events == []
    assert history.messages == []
