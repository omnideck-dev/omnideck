"""Publishing and chat lookup through the running execution."""

from __future__ import annotations

import asyncio

from agent_core import ExecutionContext
from agent_runtime import current_conversation_id, publish_current
from events import AgentEvent, ContentPayload, ExecutionControl
from tests.recording_sink import RecordingSink


def _content(text: str) -> AgentEvent:
    return AgentEvent(payload=ContentPayload(type="content", content=text))


def test_publish_current_goes_to_the_running_execution() -> None:
    sink = RecordingSink()
    context = ExecutionContext(
        execution_id="root.a.1", agent_name="A", conversation_id="c1", run_id="r1",
        event_sink=sink, control=ExecutionControl(asyncio.Event()),
    )
    with context.bind():
        publish_current(_content("hi"))
        assert current_conversation_id() == "c1"
    (event,) = sink.events
    assert (event.agent_id, event.agent_name, event.payload.content) == ("root.a.1", "A", "hi")


def test_nothing_is_running_outside_an_execution() -> None:
    publish_current(_content("hi"))
    assert current_conversation_id() is None
