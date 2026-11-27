"""Tests for the load_skill and list_available_skills tools an agent gets from its factory.

load_skill resolves a skill by name from the store and adds it (tools + prompt)
to the active AgentCapabilities. The factory gets a fixed 'coding' tool category.
"""

from unittest.mock import MagicMock

import pytest

from agent_core import AgentCapabilities, agent_span
from agents import AgentProfile
from skills import SkillRecord
from tool_catalog import ToolCategory
from tests.unit.agent_core._execution_inputs import bound_sink
from tests.unit.agent_runtime.support import Stores, make_factory


def _make_tool(name: str):
    async def tool() -> str:
        return name

    tool.__name__ = name
    return tool


async def _no_spawn(instructions: str, profile: str) -> str:
    """Spawn a sub-agent.

    Args:
        instructions: Task description.
        profile: Agent profile ID.
    """
    raise AssertionError("load_skill tests must not spawn")


async def _capabilities(stores: Stores) -> AgentCapabilities:
    factory = make_factory(stores, {"coding": ToolCategory("coding", "Coding", "", [_make_tool("new_tool")])})
    return await factory.build_capabilities(
        AgentProfile(id="p", name="P", model="m", allow_load_skills=True), spawn_agent=_no_spawn,
    )


def _tool(state: AgentCapabilities, name: str):
    return next(t for t in state.tools if t.__name__ == name)


@pytest.mark.unit
async def test_load_adds_tools(stores):
    stores.skills.save(SkillRecord(id="test_sk", name="test_sk", prompt="Use these.", tool_categories=["coding"]))
    state = await _capabilities(stores)
    async with agent_span("TEST", agent_capabilities=state):
        result = await _tool(state, "load_skill")("test_sk")
    assert "new_tool" in {t.__name__ for t in state.tools}
    assert "test_sk" in state.loaded_skill_ids
    assert "Loaded" in result


@pytest.mark.unit
async def test_load_returns_confirmation(stores):
    stores.skills.save(SkillRecord(id="prompted", name="prompted", prompt="Follow this workflow.", tool_categories=[]))
    state = await _capabilities(stores)
    async with agent_span("TEST", agent_capabilities=state):
        result = await _tool(state, "load_skill")("prompted")
    assert "Loaded" in result
    assert "system prompt" in result


@pytest.mark.unit
async def test_already_loaded(stores):
    stores.skills.save(SkillRecord(id="once", name="once", tool_categories=["coding"]))
    state = await _capabilities(stores)
    load_skill = _tool(state, "load_skill")
    async with agent_span("TEST", agent_capabilities=state):
        await load_skill("once")
        result = await load_skill("once")
    assert "already loaded" in result


@pytest.mark.unit
async def test_unknown_skill_lists_available(stores):
    stores.skills.save(SkillRecord(id="real", name="real", tool_categories=["coding"]))
    state = await _capabilities(stores)
    async with agent_span("TEST", agent_capabilities=state):
        result = await _tool(state, "load_skill")("bogus")
    assert "Unknown skill 'bogus'" in result
    assert "Available: real" in result


@pytest.mark.unit
async def test_load_without_resolver_reports_internal_error(stores):
    stores.skills.save(SkillRecord(id="real", name="real", tool_categories=["coding"]))
    load_skill = _tool(await _capabilities(stores), "load_skill")
    with bound_sink(MagicMock(), capabilities=AgentCapabilities([])):
        result = await load_skill("real")
    assert result == "Error: no skill resolver for this agent (internal error)"


@pytest.mark.unit
async def test_list_available_lists_saved_skills(stores):
    stores.skills.save(SkillRecord(id="a", name="alpha", description="first"))
    stores.skills.save(SkillRecord(id="b", name="beta", description="second"))
    result = _tool(await _capabilities(stores), "list_available_skills")()
    assert "alpha: first" in result
    assert "beta: second" in result


@pytest.mark.unit
async def test_no_active_agent_capabilities(stores):
    result = await _tool(await _capabilities(stores), "load_skill")("anything")
    assert "Error" in result
