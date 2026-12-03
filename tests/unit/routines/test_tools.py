"""Routine planning tools."""

import re
from typing import Any

import pytest

from conversations import ConversationFiles
from agents import AgentProfile, AgentProfileStore
from routines import RoutineStore, make_routine_tools

_TASK = {"key": "t1", "description": "task 1", "instruction": "do the thing", "agent_profile": "computron"}


@pytest.fixture
def profiles(tmp_path) -> AgentProfileStore:
    store = AgentProfileStore(tmp_path / "agent_profiles")
    store.save(AgentProfile(id="computron", name="Computron", model="m"))
    store.save(AgentProfile(id="code_expert", name="Code Expert", model="m"))
    return store


@pytest.fixture
def store(tmp_path) -> RoutineStore:
    return RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=ConversationFiles(tmp_path / "conversations").delete_conversation)


@pytest.fixture
def tools(store, profiles) -> dict[str, Any]:
    return {tool.__name__: tool for tool in make_routine_tools(store, profiles)}


async def create_routine(
    tools: dict[str, Any],
    description: str,
    tasks: list[dict[str, Any]],
    cron: str | None = None,
    timezone: str | None = None,
) -> str:
    """Build a draft dict and commit it, matching the old create_routine signature."""
    draft: dict[str, Any] = {"description": description, "tasks": tasks}
    if cron is not None:
        draft["cron"] = cron
    if timezone is not None:
        draft["timezone"] = timezone
    return await tools["commit_routine"](draft)


def _extract_id(result_str):
    """Extract id=... from a tool result string."""
    match = re.search(r"id=(\w+)", result_str)
    assert match, f"No id found in: {result_str}"
    return match.group(1)


@pytest.mark.unit
async def test_one_shot_routine_spawns_run(tools, store):
    """One-shot routine (no cron) auto-spawns a run."""
    result = await create_routine(tools, "one shot routine", tasks=[_TASK])
    assert "one shot routine" in result
    routine_id = _extract_id(result)

    runs = store.get_routine_runs(routine_id)
    assert len(runs) == 1


@pytest.mark.unit
async def test_recurring_routine_no_auto_run(tools, store):
    """Recurring routine does not auto-spawn a run."""
    result = await create_routine(tools, "recurring", tasks=[_TASK], cron="0 */2 * * *")
    routine_id = _extract_id(result)

    runs = store.get_routine_runs(routine_id)
    assert len(runs) == 0


@pytest.mark.unit
async def test_empty_description_returns_error(tools):
    """Empty description returns an error string."""
    result = await create_routine(tools, "", tasks=[_TASK])
    assert "Error" in result


@pytest.mark.unit
async def test_empty_tasks_returns_error(tools):
    """Empty tasks list returns an error string."""
    result = await create_routine(tools, "routine", tasks=[])
    assert "Error" in result


@pytest.mark.unit
async def test_bad_cron_returns_error(tools):
    """Invalid cron returns an error string."""
    result = await create_routine(tools, "routine", tasks=[_TASK], cron="not a cron")
    assert "Error" in result


@pytest.mark.unit
async def test_creates_all_tasks(tools, store):
    """All submitted tasks are persisted."""
    tasks_input = [
        {"key": "a", "description": "A", "instruction": "do A", "agent_profile": "computron"},
        {"key": "b", "description": "B", "instruction": "do B", "agent_profile": "computron"},
    ]
    result = await create_routine(tools, "multi", tasks=tasks_input)
    routine_id = _extract_id(result)

    stored = store.list_tasks(routine_id)
    assert len(stored) == 2
    assert {t.description for t in stored} == {"A", "B"}


@pytest.mark.unit
async def test_task_dependencies_resolved(tools, store):
    """depends_on keys are resolved to real task IDs."""
    tasks_input = [
        {"key": "first", "description": "first task", "instruction": "do first", "agent_profile": "computron"},
        {
            "key": "second", "description": "second task", "instruction": "do second",
            "depends_on": ["first"], "agent_profile": "computron",
        },
    ]
    result = await create_routine(tools, "dep routine", tasks=tasks_input)
    routine_id = _extract_id(result)

    stored = store.list_tasks(routine_id)
    by_desc = {t.description: t for t in stored}
    first_id = by_desc["first task"].id
    assert by_desc["second task"].depends_on == [first_id]


@pytest.mark.unit
async def test_missing_agent_profile_returns_error(tools):
    """A task without agent_profile returns an error."""
    task = {"key": "t1", "description": "task", "instruction": "do it"}
    result = await create_routine(tools, "routine", tasks=[task])
    assert "Error" in result
    assert "agent_profile" in result


@pytest.mark.unit
async def test_task_agent_profile_persists(tools, store):
    """Task agent_profile is saved on the stored task."""
    task = {**_TASK, "agent_profile": "code_expert"}
    result = await create_routine(tools, "routine", tasks=[task])
    routine_id = _extract_id(result)

    stored = store.list_tasks(routine_id)
    assert stored[0].agent_profile == "code_expert"


@pytest.mark.unit
async def test_disabled_agent_profile_rejected(tools, profiles):
    """Referencing a disabled profile returns an error with available list."""
    profiles.save(AgentProfile(id="on", name="On", model="m", enabled=True))
    profiles.save(AgentProfile(id="off", name="Off", model="m", enabled=False))

    task = {**_TASK, "agent_profile": "off"}
    result = await create_routine(tools, "routine", tasks=[task])
    assert "Error" in result
    assert "disabled" in result
    assert "'off'" in result
    assert "'on'" in result
    assert "'off'" not in result.split("Available:")[-1]


@pytest.mark.unit
async def test_unknown_agent_profile_rejected(tools, profiles):
    """Referencing an unknown profile returns an error."""
    profiles.save(AgentProfile(id="on", name="On", model="m", enabled=True))

    task = {**_TASK, "agent_profile": "nope"}
    result = await create_routine(tools, "routine", tasks=[task])
    assert "Error" in result
    assert "unknown" in result
    assert "'nope'" in result


@pytest.mark.unit
async def test_duplicate_key_returns_error(tools):
    """Duplicate task keys return an error without writing anything."""
    tasks_input = [
        {"key": "dup", "description": "A", "instruction": "inst"},
        {"key": "dup", "description": "B", "instruction": "inst"},
    ]
    result = await create_routine(tools, "routine", tasks=tasks_input)
    assert "Error" in result


@pytest.mark.unit
async def test_unknown_dep_returns_error(tools):
    """A depends_on key not in the task list returns an error."""
    tasks_input = [
        {"key": "a", "description": "A", "instruction": "inst", "depends_on": ["nonexistent"]},
    ]
    result = await create_routine(tools, "routine", tasks=tasks_input)
    assert "Error" in result


@pytest.mark.unit
async def test_forward_dep_returns_error(tools):
    """A task may not depend on a key that appears later in the list."""
    tasks_input = [
        {"key": "a", "description": "A", "instruction": "inst", "depends_on": ["b"]},
        {"key": "b", "description": "B", "instruction": "inst"},
    ]
    result = await create_routine(tools, "routine", tasks=tasks_input)
    assert "Error" in result


@pytest.mark.unit
async def test_missing_task_key_returns_error(tools):
    """A task without a key returns an error."""
    result = await create_routine(tools, "routine", tasks=[{"description": "A", "instruction": "inst"}])
    assert "Error" in result


@pytest.mark.unit
async def test_missing_task_instruction_returns_error(tools):
    """A task without instruction returns an error."""
    result = await create_routine(tools, "routine", tasks=[{"key": "a", "description": "A"}])
    assert "Error" in result


@pytest.mark.unit
async def test_one_shot_run_includes_task_results(tools, store):
    """The auto-spawned run has task results for all tasks, not zero."""
    tasks_input = [
        {"key": "a", "description": "A", "instruction": "do A", "agent_profile": "computron"},
        {"key": "b", "description": "B", "instruction": "do B", "agent_profile": "computron"},
    ]
    result = await create_routine(tools, "routine", tasks=tasks_input)
    routine_id = _extract_id(result)

    runs = store.get_routine_runs(routine_id)
    assert len(runs) == 1
    task_results = store.get_task_results(runs[0].id)
    assert len(task_results) == 2


@pytest.mark.unit
async def test_list_routines(tools):
    """List routines returns all routines."""
    await create_routine(tools, "g1", tasks=[_TASK])
    await create_routine(tools, "g2", tasks=[_TASK])
    result = await tools["list_routines"]()
    assert "g1" in result
    assert "g2" in result


@pytest.mark.unit
async def test_list_routines_filtered(tools, store):
    """List routines with status filter."""
    routine_id = _extract_id(await create_routine(tools, "g1", tasks=[_TASK]))
    store.set_routine_status(routine_id, "paused")
    result = await tools["list_routines"](status="active")
    assert "No routines found" in result


@pytest.mark.unit
async def test_list_tasks(tools):
    """List tasks for a routine."""
    routine_id = _extract_id(await create_routine(tools, "routine", tasks=[_TASK]))
    result = await tools["list_tasks"](routine_id)
    assert "task 1" in result


@pytest.mark.unit
async def test_timezone_defaults_to_the_store_zone(tools):
    """Routine timezone defaults to the configured routines timezone."""
    result = await create_routine(tools, "routine with tz", tasks=[_TASK])
    assert "timezone=UTC" in result


@pytest.mark.unit
async def test_timezone_parameter(tools):
    """Routine timezone is set when provided."""
    result = await create_routine(tools, "routine with tz", tasks=[_TASK], cron="0 * * * *", timezone="America/Chicago")
    assert "timezone=America/Chicago" in result
