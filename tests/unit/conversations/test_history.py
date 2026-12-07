"""Tests for ConversationHistory — events-first edition."""

import pytest

from conversations import ConversationHistory

pytestmark = pytest.mark.unit


def _user(content: str, evt_id: str = "evt_u") -> dict:
    return {
        "id": evt_id,
        "type": "user_message",
        "timestamp": "2026-01-01T00:00:00",
        "conversation_id": "test",
        "agent_id": "test-agent",
        "depth": 0,
        "content": content,
        "attachments": [],
    }


def _iter(content: str, idx: int = 0, evt_id: str = "evt_i") -> dict:
    return {
        "id": evt_id,
        "type": "iteration",
        "timestamp": f"2026-01-01T00:00:{10 + idx:02d}",
        "conversation_id": "test",
        "agent_id": "test-agent",
        "depth": 0,
        "iteration_index": idx,
        "content": content,
        "thinking": None,
        "tool_calls": [],
    }


def _agent_started(agent_id: str = "test-agent", name: str = "test-agent", parent: str | None = None) -> dict:
    return {
        "id": f"evt_started_{agent_id}",
        "type": "agent_started",
        "timestamp": "2026-01-01T00:00:00",
        "conversation_id": "test",
        "agent_id": agent_id,
        "agent_name": name,
        "parent_agent_id": parent,
        "depth": 0 if parent is None else 1,
    }


def test_empty_init():
    h = ConversationHistory(conversation_id="test")
    assert h.messages == []
    assert h.non_system_messages == []
    assert h.scoped_events == []


def test_set_system_message_replaces():
    h = ConversationHistory(conversation_id="test")
    h.set_system_message("old")
    h.set_system_message("new")
    assert h.messages == [{"role": "system", "content": "new"}]


def test_set_system_message_when_absent():
    h = ConversationHistory(conversation_id="test")
    h.set_system_message("sys")
    assert h.messages == [{"role": "system", "content": "sys"}]


def test_derived_view_after_seeding():
    h = ConversationHistory(conversation_id="test")
    h.seed_events([_agent_started(), _user("hi"), _iter("hello")])
    assert h.non_system_messages == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello", "agent_name": "test-agent"},
    ]


def test_messages_prepends_system_to_derived():
    h = ConversationHistory(conversation_id="test")
    h.set_system_message("sys")
    h.seed_events([_agent_started(), _user("hi"), _iter("hello")])
    assert h.messages[0] == {"role": "system", "content": "sys"}
    assert len(h.messages) == 3


def test_seed_events_replaces_existing_log():
    h = ConversationHistory(conversation_id="test")
    h.seed_events([_agent_started(), _user("first")])
    h.seed_events([_agent_started(), _user("second")])
    assert h.non_system_messages == [{"role": "user", "content": "second"}]
