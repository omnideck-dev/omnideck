"""Tests for skill resolution and application capability composition.

resolve_skill maps a stored record's tool category ids to live tools via
``tool_categories`` and bundles them into a runtime Skill. AgentFactory
assembles a profile's AgentCapabilities: base tools (spawn/load gated by its autonomy
toggles) plus its skills added as units, so prompts and tools both apply. These
supply a fixed set of tool categories — what each category resolves to is the
category registry's concern, tested separately.
"""

import pytest

from agents import AgentProfile
from agent_core import agent_span
from agent_runtime import AgentFactory, load_skill
from conversations import load_loaded_skills, save_loaded_skills
from tool_catalog import ToolCategory, resolve_skill, resolve_skill_by_name
from skills import (
    SESSION_GOAL_SKILL_ID, SkillRecord, list_available_skills, save_skill_record,
)


async def spawn_agent(instructions: str, profile: str, agent_name: str = "SUB_AGENT") -> str:
    """Spawn a sub-agent.

    Args:
        instructions: Task description.
        profile: Agent profile ID.
        agent_name: Short name for the UI.
    """
    raise AssertionError("Composition tests must not execute children")


_spawn_tool = spawn_agent


def _tool(name):
    def f(): ...

    f.__name__ = name
    return f


def _categories() -> dict[str, ToolCategory]:
    return {
        "coding": ToolCategory("coding", "Coding", "", [_tool("read_file"), _tool("run_bash_cmd")]),
        "memory": ToolCategory("memory", "Memory", "", [_tool("remember")]),
        "email": ToolCategory("email", "Email", "", [_tool("search_email")]),
        "browser": ToolCategory("browser", "Browser", "", [_tool("open_url")]),
    }


async def _cats(*_args):
    return _categories()


def _factory() -> AgentFactory:
    return AgentFactory(tool_categories=_cats)


def _names(tools):
    return {t.__name__ for t in tools}


def _profile(**overrides) -> AgentProfile:
    base = {"id": "p", "name": "P", "model": "m"}
    base.update(overrides)
    return AgentProfile(**base)


@pytest.mark.unit
async def test_resolve_builds_prompt_and_tools():
    save_skill_record(SkillRecord(id="coder", name="Coder", prompt="Write code.", tool_categories=["coding"]))
    skill = await resolve_skill("coder", categories=_categories())
    assert skill is not None
    assert (skill.id, skill.name, skill.prompt) == ("coder", "Coder", "Write code.")
    assert "read_file" in _names(skill.tools)


@pytest.mark.unit
async def test_resolve_unknown_id_returns_none():
    assert await resolve_skill("nope", categories=_categories()) is None


@pytest.mark.unit
async def test_resolve_unknown_category_contributes_nothing():
    save_skill_record(SkillRecord(id="x", name="X", tool_categories=["bogus"]))
    skill = await resolve_skill("x", categories=_categories())
    assert skill.tools == []


@pytest.mark.unit
async def test_resolve_combines_multiple_categories():
    save_skill_record(SkillRecord(id="a", name="A", tool_categories=["coding", "email"]))
    names = _names((await resolve_skill("a", categories=_categories())).tools)
    assert {"read_file", "search_email"} <= names


@pytest.mark.unit
async def test_resolve_rename_keeps_id_resolvable():
    save_skill_record(SkillRecord(id="coder", name="Coder", tool_categories=["coding"]))
    save_skill_record(SkillRecord(id="coder", name="Renamed", tool_categories=["coding"]))
    skill = await resolve_skill("coder", categories=_categories())
    assert skill is not None
    assert skill.name == "Renamed"


@pytest.mark.unit
async def test_resolve_by_name():
    save_skill_record(SkillRecord(id="abc123", name="My Skill", tool_categories=["memory"]))
    skill = await resolve_skill_by_name("My Skill", categories=_categories())
    assert skill is not None
    assert skill.id == "abc123"


@pytest.mark.unit
async def test_build_includes_base_tools():
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=[]))
    assert {"save_to_scratchpad", "datetime_tool"} <= _names(state.tools)


@pytest.mark.unit
async def test_build_honors_allow_spawn():
    on = _names(
        (await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(allow_spawn=True))).tools
    )
    off = _names(
        (await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(allow_spawn=False))).tools
    )
    assert "spawn_agent" in on
    assert "spawn_agent" not in off


@pytest.mark.unit
async def test_build_honors_allow_load_skills():
    on = _names(
        (
            await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(allow_load_skills=True))
        ).tools
    )
    off = _names(
        (
            await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(allow_load_skills=False))
        ).tools
    )
    assert "load_skill" in on
    assert "load_skill" not in off


@pytest.mark.unit
async def test_build_adds_profile_skill_tools():
    save_skill_record(SkillRecord(id="coder", name="Coder", tool_categories=["coding"]))
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=["coder"]))
    assert "read_file" in _names(state.tools)


@pytest.mark.unit
async def test_browser_selection_adds_application_capability():
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool,
        profile=_profile(
            browser_profile_id="default",
        ),
    )

    assert "open_url" in _names(state.tools)
    assert "Browser automation." in state.build_prompt_extensions()
    assert "browser" not in state.skill_ids


@pytest.mark.unit
async def test_stale_browser_skill_cannot_bypass_disabled_browser():
    save_skill_record(
        SkillRecord(
            id="browser",
            name="Browser",
            prompt="Browse websites.",
            tool_categories=["browser"],
        )
    )
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool, profile=_profile(skills=["browser"], browser_profile_id=None)
    )
    assert "open_url" not in _names(state.tools)
    assert "browser" not in state.skill_ids


@pytest.mark.unit
async def test_custom_skill_cannot_grant_browser_category():
    save_skill_record(
        SkillRecord(
            id="custom",
            name="Custom",
            tool_categories=["browser"],
        )
    )
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool, profile=_profile(skills=["custom"], browser_profile_id=None)
    )
    assert "open_url" not in _names(state.tools)


@pytest.mark.unit
async def test_build_profile_skills_stay_out_of_loaded_delta():
    """A profile's skills attach but aren't part of the persisted delta, so the
    profile is re-derived each turn and a profile edit isn't pinned to a
    conversation by stale metadata."""
    save_skill_record(SkillRecord(id="coder", name="Coder", tool_categories=["coding"]))
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=["coder"]))
    assert "coder" in state.skill_ids
    assert state.loaded_skill_ids == frozenset()


@pytest.mark.unit
async def test_build_adds_profile_skill_prompts():
    save_skill_record(SkillRecord(id="coder", name="Coder", prompt="Write code.", tool_categories=["coding"]))
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=["coder"]))
    section = state.build_prompt_extensions()
    assert "Coder" in section
    assert "Write code." in section


@pytest.mark.unit
async def test_build_skips_unknown_skill():
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=["ghost"]))
    assert "datetime_tool" in _names(state.tools)  # base intact, no crash


@pytest.mark.unit
async def test_build_dedups_tools_by_name():
    save_skill_record(SkillRecord(id="m1", name="M1", tool_categories=["memory"]))
    save_skill_record(SkillRecord(id="m2", name="M2", tool_categories=["memory"]))
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=["m1", "m2"]))
    assert [t.__name__ for t in state.tools].count("remember") == 1


@pytest.mark.unit
async def test_build_restores_conversation_loaded_skills():
    """With a conversation id, skills loaded in earlier turns are restored on
    top of the profile's skills — read from conversation metadata."""
    save_skill_record(SkillRecord(id="coder", name="Coder", tool_categories=["coding"]))
    save_loaded_skills("c1", frozenset({"coder"}))
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool, profile=_profile(skills=[]), conversation_id="c1"
    )
    assert "coder" in state.loaded_skill_ids
    assert "read_file" in _names(state.tools)


@pytest.mark.unit
async def test_build_without_conversation_id_skips_restore():
    """No conversation id means no restored skills."""
    save_skill_record(SkillRecord(id="coder", name="Coder", tool_categories=["coding"]))
    save_loaded_skills("c1", frozenset({"coder"}))
    state = await _factory().build_capabilities(spawn_agent=_spawn_tool, profile=_profile(skills=[]))
    assert state.loaded_skill_ids == frozenset()


@pytest.mark.unit
async def test_restore_skips_skills_the_profile_already_has():
    save_skill_record(SkillRecord(id="coder", name="Coder", tool_categories=["coding"]))
    save_loaded_skills("c1", frozenset({"coder"}))
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool, profile=_profile(skills=["coder"]), conversation_id="c1"
    )
    assert "coder" in state.skill_ids
    assert state.loaded_skill_ids == frozenset()


@pytest.mark.unit
async def test_restore_skips_unresolvable_id():
    save_loaded_skills("c1", frozenset({"ghost"}))
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool, profile=_profile(skills=[]), conversation_id="c1"
    )
    assert state.loaded_skill_ids == frozenset()
    assert load_loaded_skills("c1") == {"ghost"}


@pytest.mark.unit
async def test_internal_goal_skill_cannot_be_granted_from_user_records():
    save_skill_record(SkillRecord(
        id=SESSION_GOAL_SKILL_ID, name="Session goal", prompt="Wrong instructions",
        tool_categories=["coding"],
    ))
    save_loaded_skills("chat", frozenset({SESSION_GOAL_SKILL_ID}))
    state = await _factory().build_capabilities(
        spawn_agent=_spawn_tool, profile=_profile(skills=[SESSION_GOAL_SKILL_ID]),
        conversation_id="chat",
    )
    assert SESSION_GOAL_SKILL_ID not in state.skill_ids
    assert "read_file" not in _names(state.tools)
    assert "Session goal" not in list_available_skills()
    async with agent_span("TEST", agent_capabilities=state):
        assert "Unknown skill" in await load_skill("Session goal")
