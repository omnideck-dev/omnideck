"""Test plumbing for the events-first history model.

Production code routes message changes through the execution's publish and
the dispatcher; ConversationHistory derives its view from the resulting
event log. Unit tests typically bypass the dispatcher and assert on the
history surface directly.

This conftest bridges the two worlds: it patches
``ConversationHistory.__init__`` to seed an event log from any initial
messages, and registers each such history with a bridge sink. The test
executor inputs publish into that sink, which forwards every event into the
registered histories. Tests using the ``ConversationHistory([...])`` +
``AgentExecutor.execute`` pattern see the history surface populated.
"""

from __future__ import annotations

from typing import Any

import pytest

from conversations import ConversationHistory
from tests.unit.agent_core._execution_inputs import TEST_AGENT_ID, TEST_AGENT_NAME, HistoryBridge, use_bridge

_TEST_CONV_ID = "test"
_TEST_AGENT_ID = TEST_AGENT_ID
_TEST_AGENT_NAME = TEST_AGENT_NAME


def _event_envelope(evt_id: str, evt_type: str, idx: int) -> dict[str, Any]:
    return {
        "id": evt_id,
        "type": evt_type,
        "timestamp": f"2026-01-01T00:00:{idx:02d}",
        "conversation_id": _TEST_CONV_ID,
        "agent_id": _TEST_AGENT_ID,
        "agent_name": _TEST_AGENT_NAME,
        "depth": 0,
    }


def _seed_events_from_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Translate a list of message dicts into the flat event shape.

    If the messages list has no user message, a synthetic anchor user
    message is injected so derived-view tests have an anchor without
    forcing every test to fabricate one explicitly.
    """
    events: list[dict[str, Any]] = [{
        **_event_envelope("evt_test_started", "agent_started", 0),
        "parent_agent_id": None,
    }]
    if not any(m.get("role") == "user" for m in messages):
        events.append({
            **_event_envelope("evt_test_anchor_user", "user_message", 0),
            "content": "(test anchor)",
            "attachments": [],
        })
    for i, m in enumerate(messages, start=1):
        role = m.get("role")
        if role == "system":
            continue
        if role == "user":
            events.append({
                **_event_envelope(f"evt_test_u{i}", "user_message", i),
                "content": m.get("content", ""),
                "attachments": [],
            })
        elif role == "assistant":
            tcs = []
            for tc in (m.get("tool_calls") or []):
                fn = tc.get("function") or {}
                tcs.append({
                    "id": tc.get("id"),
                    "name": fn.get("name"),
                    "arguments": fn.get("arguments"),
                })
            events.append({
                **_event_envelope(f"evt_test_i{i}", "iteration", i),
                "iteration_index": i - 1,
                "content": m.get("content"),
                "thinking": m.get("thinking"),
                "tool_calls": tcs,
            })
        elif role == "tool":
            events.append({
                **_event_envelope(f"evt_test_t{i}", "tool_result", i),
                "tool_call_id": m.get("tool_call_id"),
                "tool_name": m.get("tool_name"),
                "content": m.get("content", ""),
            })
    return events


@pytest.fixture(autouse=True)
def _events_first_test_bridge(monkeypatch):
    """Seed histories from initial messages and forward executor events into them."""
    bridge = HistoryBridge()
    original_init = ConversationHistory.__init__

    def patched_init(self, messages: list[dict[str, Any]] | None = None,
                      *,
                      conversation_id: str | None = None,
                      agent_id: str | None = None) -> None:
        explicit = conversation_id is not None
        if not explicit:
            conversation_id = _TEST_CONV_ID
            agent_id = agent_id or _TEST_AGENT_ID
        system_message = next(
            (m.get("content", "") for m in (messages or []) if m.get("role") == "system"),
            None,
        )
        original_init(self, conversation_id=conversation_id, agent_id=agent_id)
        if system_message:
            self.set_system_message(system_message)
        if messages and not explicit:
            self.seed_events(_seed_events_from_messages(messages))
        if not explicit:
            bridge.histories.append(self)

    monkeypatch.setattr(ConversationHistory, "__init__", patched_init)
    with use_bridge(bridge):
        yield bridge
