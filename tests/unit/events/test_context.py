"""Publishing an event to the sink bound for the current scope."""

from __future__ import annotations

from events import AgentEvent, ContentPayload, bind_scope, get_conversation_id, get_current_agent_id, publish_event
from tests.recording_sink import RecordingSink


def _content(text: str) -> AgentEvent:
    return AgentEvent(payload=ContentPayload(type="content", content=text))


def test_publish_event_attributes_the_current_agent() -> None:
    sink = RecordingSink()
    with bind_scope(sink, conversation_id="c1", frames=(("root.a.1", "A"),)):
        publish_event(_content("hi"))
    (event,) = sink.events
    assert (event.agent_id, event.agent_name, event.depth) == ("root.a.1", "A", 0)


def test_publish_event_attributes_a_nested_agent_by_its_depth() -> None:
    sink = RecordingSink()
    with bind_scope(sink, conversation_id="c1", frames=(("root.a.1", "A"), ("root.a.1.b.2", "B"))):
        publish_event(_content("hi"))
    (event,) = sink.events
    assert (event.agent_id, event.agent_name, event.depth) == ("root.a.1.b.2", "B", 1)


def test_scope_restores_the_outer_binding_when_it_ends() -> None:
    outer, inner = RecordingSink(), RecordingSink()
    with bind_scope(outer, conversation_id="outer", frames=(("root.a.1", "A"),)):
        with bind_scope(inner, conversation_id="inner", frames=(("root.b.1", "B"),)):
            publish_event(_content("inner"))
        publish_event(_content("outer"))
        assert (get_conversation_id(), get_current_agent_id()) == ("outer", "root.a.1")
    assert [event.payload.content for event in inner.events] == ["inner"]
    assert [event.payload.content for event in outer.events] == ["outer"]
    assert get_conversation_id() is None


def test_publish_event_is_dropped_when_no_sink_is_bound() -> None:
    publish_event(_content("hi"))
