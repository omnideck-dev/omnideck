"""ConversationHistory event writes and observer fan-out."""

import asyncio

import pytest

from conversations import ConversationHistory
from events import AgentEvent, UserMessagePayload

pytestmark = pytest.mark.unit


def _seed_root_agent(h: ConversationHistory, agent_id: str = "root.computron.1") -> str:
    """Seed a root agent_started so user_message events are scoped to a
    root agent and build_llm_view will include them."""
    from events import AgentStartedPayload
    h.add_event(AgentEvent(
        payload=AgentStartedPayload(
            type="agent_started", agent_id=agent_id,
            agent_name="COMPUTRON", parent_agent_id=None,
        ),
        agent_id=agent_id, agent_name="COMPUTRON", depth=0,
    ))
    return agent_id


def test_add_event_is_synchronous_for_derived_view():
    """The whole point of conversation-owns-the-log: derived view reflects
    the new event before add_event returns. Caller does not need to await
    or sleep(0) to see its own publish."""
    h = ConversationHistory(conversation_id="c1")
    agent_id = _seed_root_agent(h)
    evt = AgentEvent(
        payload=UserMessagePayload(type="user_message", content="hello"),
        agent_id=agent_id, agent_name="COMPUTRON", depth=0,
    )
    h.add_event(evt)
    # No await between add_event and read — the message must be present.
    msgs = h.messages
    assert any(m.get("role") == "user" and m.get("content") == "hello" for m in msgs)


def test_add_event_notifies_sync_observer_inline():
    """Sync observers receive the event before add_event returns — no
    deferral through call_soon."""
    h = ConversationHistory(conversation_id="c1")
    received: list[AgentEvent] = []
    h.subscribe(received.append)
    h.add_event(AgentEvent(payload=UserMessagePayload(
        type="user_message", content="x",
    )))
    # No yield, no sleep — the observer ran inline.
    assert len(received) == 1


def test_add_event_filters_transient_types_from_in_memory_log():
    """Streaming content deltas are observer-only — fanned out to the SSE
    stream but never retained in the in-memory log (the final iteration
    event carries the assistant message). They feed neither the LLM view
    nor a warm resume."""
    from events import ContentPayload
    h = ConversationHistory(conversation_id="c1")
    h.add_event(AgentEvent(payload=ContentPayload(type="content", content="streaming")))
    assert h.recorded_events == []


def test_add_event_retains_warm_resume_types():
    """file_output (inline file blocks) and spawn_requested (sub-agent cards)
    must be retained in the in-memory log. A warm-cache resume replays this
    log, so dropping them loses previews/spawn cards that a cold disk resume
    keeps. Regression guard for the warm-resume bug."""
    from events import FileOutputPayload, SpawnRequestedPayload
    h = ConversationHistory(conversation_id="c1")
    h.add_event(AgentEvent(payload=FileOutputPayload(
        type="file_output", filename="x.txt", content_type="text/plain", path="/tmp/x.txt",
    )))
    h.add_event(AgentEvent(payload=SpawnRequestedPayload(
        type="spawn_requested", correlation_id="corr-1",
    )))
    assert [e["type"] for e in h.recorded_events] == ["file_output", "spawn_requested"]


def test_add_event_retains_any_event_with_model_text():
    from goals import GoalEventPayload, GoalTransitionData
    h = ConversationHistory(conversation_id="c1")
    h.add_event(AgentEvent(
        payload=GoalEventPayload(type="goal", goal_id="g1", data=GoalTransitionData(kind="edited")),
        model_text="The user edited the goal.",
    ))
    assert [e["type"] for e in h.recorded_events] == ["goal"]


def test_add_event_skips_feature_events_without_model_text():
    from goals import GoalEventPayload, GoalTransitionData
    h = ConversationHistory(conversation_id="c1")
    h.add_event(AgentEvent(
        payload=GoalEventPayload(type="goal", goal_id="g1", data=GoalTransitionData(kind="edited")),
    ))
    assert h.recorded_events == []


# ── observer fan-out edge cases ───────────────────────────────────────


def test_subscribe_is_idempotent():
    """Subscribing the same handler twice is a no-op — the handler should
    still receive each event exactly once, not duplicated."""
    h = ConversationHistory(conversation_id="c1")
    received: list[AgentEvent] = []
    h.subscribe(received.append)
    h.subscribe(received.append)
    h.add_event(AgentEvent(payload=UserMessagePayload(
        type="user_message", content="hi",
    )))
    assert len(received) == 1


def test_unsubscribe_unknown_handler_is_safe():
    """Unsubscribing a handler that was never subscribed must not raise."""
    h = ConversationHistory(conversation_id="c1")
    def _noop(_evt: AgentEvent) -> None:
        pass
    # Should not raise.
    h.unsubscribe(_noop)


def test_unsubscribe_during_publish_does_not_break_fanout():
    """An observer that removes itself while being notified must not
    cause add_event to crash or skip subsequent observers."""
    h = ConversationHistory(conversation_id="c1")
    other_received: list[AgentEvent] = []

    def _self_removing(evt: AgentEvent) -> None:
        h.unsubscribe(_self_removing)

    h.subscribe(_self_removing)
    h.subscribe(other_received.append)
    h.add_event(AgentEvent(payload=UserMessagePayload(
        type="user_message", content="x",
    )))
    # _self_removing ran and unsubscribed; other observer still got the event.
    assert len(other_received) == 1
    # Next publish: only the other observer fires.
    h.add_event(AgentEvent(payload=UserMessagePayload(
        type="user_message", content="y",
    )))
    assert len(other_received) == 2


def test_add_event_notifies_observers_for_transient_types():
    """Transient streaming content deltas are skipped from the in-memory
    log but observers still see them — SSE streaming needs the full event
    stream even for types the log doesn't retain."""
    from events import ContentPayload
    h = ConversationHistory(conversation_id="c1")
    received: list[AgentEvent] = []
    h.subscribe(received.append)
    h.add_event(AgentEvent(payload=ContentPayload(type="content", content="streaming")))
    assert h.recorded_events == []  # not in the in-memory log
    assert len(received) == 1       # but observers got it
    assert received[0].payload.type == "content"


@pytest.mark.asyncio
async def test_drain_observers_waits_for_in_flight_async_handlers():
    """drain_observers must await any in-flight async observer tasks
    before returning so the caller can rely on disk writes etc. having
    landed at the drain point."""
    h = ConversationHistory(conversation_id="c1")
    completion_order: list[str] = []

    async def _slow(evt: AgentEvent) -> None:
        await asyncio.sleep(0.01)
        completion_order.append("observer")

    h.subscribe(_slow)
    h.add_event(AgentEvent(payload=UserMessagePayload(
        type="user_message", content="x",
    )))
    # add_event scheduled the async observer but did not await it.
    assert completion_order == []
    await h.drain_observers()
    completion_order.append("drained")
    # The observer ran before drain_observers returned.
    assert completion_order == ["observer", "drained"]


# ── sub-agent shares parent conversation ──────────────────────────────


def test_sub_history_subscribed_to_parent_receives_events():
    """The pattern spawn_agent uses: a sub-agent's ConversationHistory is
    subscribed to the parent's conversation as an observer. Events
    published anywhere in the conversation must reach both the parent's
    in-memory log AND the sub-agent's, so each side can build its own
    LLM view via the agent_id filter."""
    parent = ConversationHistory(conversation_id="c1")
    sub = ConversationHistory(conversation_id="c1", agent_id="sub-id")
    parent.subscribe(sub.add_event)
    # An event published into the parent (via the canonical add_event)
    # must show up in the sub's _events too.
    parent.add_event(AgentEvent(
        payload=UserMessagePayload(type="user_message", content="hi"),
        agent_id="sub-id", agent_name="SUB", depth=1,
    ))
    assert any(
        e["type"] == "user_message" and e.get("agent_id") == "sub-id"
        for e in parent.recorded_events
    )
    assert any(
        e["type"] == "user_message" and e.get("agent_id") == "sub-id"
        for e in sub.recorded_events
    )


def test_sub_history_subscribe_unsubscribe_lifecycle():
    """spawn_agent subscribes the sub-history on enter and unsubscribes
    on exit. Simulate that lifecycle in isolation: subscribe, publish
    one event, unsubscribe, publish another — sub records the first but
    not the second, and the parent's observer list goes back to empty."""
    parent = ConversationHistory(conversation_id="c1")
    sub = ConversationHistory(conversation_id="c1", agent_id="sub-id")
    parent.subscribe(sub.add_event)
    parent.add_event(AgentEvent(
        payload=UserMessagePayload(type="user_message", content="first"),
        agent_id="sub-id", agent_name="SUB", depth=1,
    ))
    parent.unsubscribe(sub.add_event)
    parent.add_event(AgentEvent(
        payload=UserMessagePayload(type="user_message", content="post"),
        agent_id="parent-id", agent_name="PARENT", depth=0,
    ))
    sub_contents = [e["content"] for e in sub.recorded_events
                    if e["type"] == "user_message"]
    assert sub_contents == ["first"]
    assert parent._observers == []
