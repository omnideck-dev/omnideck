"""Tests for the load_skill meta-tool.

load_skill resolves a skill by name from the store and adds it (tools + prompt)
to the active AgentCapabilities. The resolver gets a fixed 'coding' tool category,
and the store lives under the per-test home folder.
"""

import functools
from unittest.mock import MagicMock

import pytest

from agent_runtime import load_skill
from skills import SkillRecord, list_available_skills, save_skill_record
from tool_catalog import ToolCategory, resolve_skill_by_name
from agent_core import AgentCapabilities
from tests.unit.agent_core._execution_inputs import bound_sink


def _make_tool(name: str):
    async def tool() -> str:
        return name

    tool.__name__ = name
    return tool


@pytest.fixture()
def agent_capabilities():
    categories = {"coding": ToolCategory("coding", "Coding", "", [_make_tool("new_tool")])}
    state = AgentCapabilities(
        [_make_tool("preexisting")],
        skill_resolver=functools.partial(resolve_skill_by_name, categories=categories),
    )
    with bound_sink(MagicMock(), capabilities=state):
        yield state


@pytest.mark.unit
async def test_load_adds_tools(agent_capabilities):
    save_skill_record(SkillRecord(id="test_sk", name="test_sk", prompt="Use these.", tool_categories=["coding"]))
    result = await load_skill("test_sk")
    assert "new_tool" in {t.__name__ for t in agent_capabilities.tools}
    assert "test_sk" in agent_capabilities.loaded_skill_ids
    assert "Loaded" in result


@pytest.mark.unit
async def test_load_returns_confirmation(agent_capabilities):
    save_skill_record(SkillRecord(id="prompted", name="prompted", prompt="Follow this workflow.", tool_categories=[]))
    result = await load_skill("prompted")
    assert "Loaded" in result
    assert "system prompt" in result


@pytest.mark.unit
async def test_already_loaded(agent_capabilities):
    save_skill_record(SkillRecord(id="once", name="once", tool_categories=["coding"]))
    await load_skill("once")
    result = await load_skill("once")
    assert "already loaded" in result


@pytest.mark.unit
async def test_unknown_skill_lists_available(agent_capabilities):
    save_skill_record(SkillRecord(id="real", name="real", tool_categories=["coding"]))
    result = await load_skill("bogus")
    assert "Unknown skill 'bogus'" in result
    assert "Available: real" in result


@pytest.mark.unit
async def test_load_without_resolver_reports_internal_error():
    save_skill_record(SkillRecord(id="real", name="real", tool_categories=["coding"]))
    with bound_sink(MagicMock(), capabilities=AgentCapabilities([])):
        result = await load_skill("real")
    assert result == "Error: no skill resolver for this agent (internal error)"


@pytest.mark.unit
def test_list_available_lists_saved_skills():
    save_skill_record(SkillRecord(id="a", name="alpha", description="first"))
    save_skill_record(SkillRecord(id="b", name="beta", description="second"))
    result = list_available_skills()
    assert "alpha: first" in result
    assert "beta: second" in result


@pytest.mark.unit
async def test_no_active_agent_capabilities():
    result = await load_skill("anything")
    assert "Error" in result
