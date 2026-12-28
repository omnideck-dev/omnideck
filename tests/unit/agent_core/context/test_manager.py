"""Tests for the ContextManager orchestrator."""

from unittest.mock import MagicMock

import pytest

from agent_core import ContextManager
from events import AgentEvent, UserMessagePayload
from agent_core import AgentCapabilities
from providers import ChatMessage, ChatResponse, TokenUsage
from tests.no_skills import no_skills
from tests.unit.agent_core._execution_inputs import make_context, make_history


def _empty_state() -> AgentCapabilities:
    return AgentCapabilities([], skill_resolver=no_skills)


@pytest.mark.unit
def test_initial_stats_with_empty_history():
    cm = ContextManager(
        history=make_history(),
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
    history = make_history()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=100_000,
        publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    before = cm.stats.context_used
    make_context(history).publish(AgentEvent(
        payload=UserMessagePayload(type="user_message", content="x" * 600, attachments=[]),
    ))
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

    history = make_history()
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
    history = make_history("x" * 300)
    publish = MagicMock()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        publish=publish,
        max_iterations=10,
        strategies=[], agent_name="test", compaction_threshold=0.75,
    )

    response = ChatResponse(message=ChatMessage(content="done"))
    assert await cm.after_model(response, history, 3, "test") is response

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
async def test_after_model_prefers_provider_reported_token_usage():
    history = make_history("tiny")
    publish = MagicMock()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=1_050_000,
        publish=publish,
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    response = ChatResponse(
        message=ChatMessage(content="done"),
        usage=TokenUsage(prompt_tokens=12_345, completion_tokens=678),
    )

    await cm.after_model(response, history, 1, "test")

    event = publish.call_args[0][0]
    assert event.payload.context_used == 13_023
    assert event.payload.context_limit == 1_050_000


@pytest.mark.asyncio
@pytest.mark.unit
async def test_after_model_emits_configured_compaction_threshold():
    history = make_history("x" * 300)
    publish = MagicMock()
    cm = ContextManager(
        history=history,
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        compaction_threshold=0.6,
        publish=publish,
        strategies=[], agent_name="test", max_iterations=10,
    )

    await cm.after_model(ChatResponse(message=ChatMessage(content="done")), history, 1, "test")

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

    history = make_history("a fairly long user message to push tokens")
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
        history=make_history(),
        agent_capabilities=_empty_state(),
        context_limit=128_000,
        publish=MagicMock(),
        strategies=[], agent_name="test", compaction_threshold=0.75, max_iterations=10,
    )
    await cm.before_model(make_history(), 1, "test")
