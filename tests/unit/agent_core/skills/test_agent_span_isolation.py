"""Tests that agent_span properly scopes the active AgentCapabilities."""

import pytest

from agent_core import AgentCapabilities, agent_span, get_active_agent_capabilities


def _make_tool(name: str):
    async def tool() -> str:
        return name
    tool.__name__ = name
    return tool


@pytest.mark.unit
class TestAgentSpanAgentCapabilitiesIsolation:
    """Verify agent_span resets and restores the active AgentCapabilities."""

    @pytest.mark.asyncio
    async def test_agent_span_creates_fresh_agent_capabilities(self):
        """Inside an agent_span, a fresh AgentCapabilities is created."""
        parent = AgentCapabilities([_make_tool("parent_tool")])
        async with agent_span("parent", agent_capabilities=parent):
            async with agent_span("child"):
                child = get_active_agent_capabilities()
                assert child is not None
                assert child is not parent
                assert child.tools == []

    @pytest.mark.asyncio
    async def test_agent_span_restores_parent(self):
        """After exiting agent_span, the parent's AgentCapabilities is restored."""
        parent = AgentCapabilities([_make_tool("parent_tool")])
        async with agent_span("parent", agent_capabilities=parent):
            async with agent_span("child"):
                child = get_active_agent_capabilities()
                assert child is not parent

            assert get_active_agent_capabilities() is parent

    @pytest.mark.asyncio
    async def test_nested_spans(self):
        """Nested agent_spans each get their own isolated scope."""
        root = AgentCapabilities([_make_tool("root")])
        async with agent_span("root", agent_capabilities=root):
            async with agent_span("level1", agent_capabilities=AgentCapabilities([_make_tool("l1")])):
                level1 = get_active_agent_capabilities()
                assert level1 is not root
                assert len(level1.tools) == 1

                async with agent_span("level2", agent_capabilities=AgentCapabilities([_make_tool("l2")])):
                    level2 = get_active_agent_capabilities()
                    assert level2 is not level1
                    assert len(level2.tools) == 1

                assert get_active_agent_capabilities() is level1

            assert get_active_agent_capabilities() is root

    @pytest.mark.asyncio
    async def test_default_creates_empty_agent_capabilities(self):
        """Without any setup, agent_span creates an empty AgentCapabilities."""
        async with agent_span("clean"):
            ls = get_active_agent_capabilities()
            assert ls is not None
            assert ls.tools == []
        assert get_active_agent_capabilities() is None
