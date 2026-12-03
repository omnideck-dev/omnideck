"""Tests for the ContextManager orchestrator."""

from unittest.mock import MagicMock

import pytest

from agent_core import ContextManager
from conversations import ConversationHistory
from agent_core import AgentCapabilities
from tests.no_skills import no_skills


def _empty_state() -> AgentCapabilities:
    return AgentCapabilities([], skill_resolver=no_skills)


@pytest.mark.unit
def test_initial_stats_with_empty_history():
    cm = ContextManager(
        history=ConversationHistory(),
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    stats = cm.stats
    assert stats.context_used == 0
    assert stats.context_limit == 128_000
    assert stats.fill_ratio == 0.0


@pytest.mark.unit
def test_stats_reflects_history_growth():
    history = ConversationHistory()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=100_000,
        publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    before = cm.stats.context_used
    history.seed_events([
        {
            "id": "evt_started",
            "type": "agent_started",
            "timestamp": "2026-01-01T00:00:00",
            "conversation_id": "test",
            "agent_id": "test-agent",
            "agent_name": "test-agent",
            "parent_agent_id": None,
        },
        {
            "id": "evt_u",
            "type": "user_message",
            "timestamp": "2026-01-01T00:00:01",
            "conversation_id": "test",
            "agent_id": "test-agent",
            "content": "x" * 600,
            "attachments": [],
        },
    ])
    after = cm.stats.context_used
    assert after > before


@pytest.mark.unit
def test_stats_includes_tools_from_agent_capabilities():
    def some_tool(name: str) -> str:
        """Echo back.

        Args:
            name: The name to echo.
        """
        return name

    history = ConversationHistory()
    cm_no_tools = ContextManager(
        history=history, agent_capabilities=AgentCapabilities([], skill_resolver=no_skills), context_limit=100_000, publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    cm_with_tools = ContextManager(
        history=history, agent_capabilities=AgentCapabilities([some_tool], skill_resolver=no_skills), context_limit=100_000, publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    assert cm_with_tools.stats.context_used > cm_no_tools.stats.context_used


@pytest.mark.asyncio
@pytest.mark.unit
async def test_after_model_publishes_event():
    history = ConversationHistory([{"role": "user", "content": "x" * 300}])
    publish = MagicMock()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        publish=publish,
        max_iterations=10,
        strategies=[], agent_name="test", compaction_threshold=0.75,
    )

    sentinel = MagicMock()
    assert await cm.after_model(sentinel, history, 3, "test") is sentinel

    publish.assert_called_once()
    event = publish.call_args[0][0]
    assert event.payload.type == "context_usage"
    assert event.payload.context_used > 0
    assert event.payload.context_limit == 128_000
    assert event.payload.iteration == 3
    assert event.payload.max_iterations == 10
    assert event.payload.compaction_threshold == 0.75


@pytest.mark.asyncio
@pytest.mark.unit
async def test_after_model_emits_configured_compaction_threshold():
    history = ConversationHistory([{"role": "user", "content": "x" * 300}])
    publish = MagicMock()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        compaction_threshold=0.6,
        publish=publish,
        strategies=[], agent_name="test", max_iterations=10,
    )

    await cm.after_model(MagicMock(), history, 1, "test")

    event = publish.call_args[0][0]
    assert event.payload.compaction_threshold == 0.6


@pytest.mark.asyncio
@pytest.mark.unit
async def test_before_model_strategy_fires_when_threshold_exceeded():
    class _FakeStrategy:
        applied = False

        def should_apply(self, history, stats):
            return stats.fill_ratio >= 0.50

        async def apply(self, history, stats):
            _FakeStrategy.applied = True

    history = ConversationHistory([
        {"role": "system", "content": "system prompt here"},
        {"role": "user", "content": "a fairly long user message to push tokens"},
    ])
    strategy = _FakeStrategy()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=20,
        publish=MagicMock(),
        strategies=[strategy],
        agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )

    await cm.before_model(history, 1, "test")
    assert strategy.applied


@pytest.mark.asyncio
@pytest.mark.unit
async def test_before_model_with_no_strategies():
    cm = ContextManager(
        history=ConversationHistory(),
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    await cm.before_model(ConversationHistory(), 1, "test")
