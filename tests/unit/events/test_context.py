"""Crediting each published event to the agent that sent it."""

from __future__ import annotations

from events import AgentEvent, ContentPayload, publish_to
from tests.recording_sink import RecordingSink


def _content(text: str) -> AgentEvent:
    return AgentEvent(payload=ContentPayload(type="content", content=text))


def test_publish_to_attributes_the_innermost_agent() -> None:
    sink = RecordingSink()
    publish_to(sink, (("root.a.1", "A"),), _content("hi"))
    (event,) = sink.events
    assert (event.agent_id, event.agent_name, event.depth) == ("root.a.1", "A", 0)


def test_publish_to_attributes_a_nested_agent_by_its_depth() -> None:
    sink = RecordingSink()
    publish_to(sink, (("root.a.1", "A"), ("root.a.1.b.2", "B")), _content("hi"))
    (event,) = sink.events
    assert (event.agent_id, event.agent_name, event.depth) == ("root.a.1.b.2", "B", 1)
