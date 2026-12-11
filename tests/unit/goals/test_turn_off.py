"""Turning Goals off stops every goal run and chat turn and leaves every goal as it was."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_runtime import AgentRunRequest
from agents import AgentProfileStore
from goals import GoalControls, GoalRunExtension, GoalStore, GoalWorkSource
from scheduling import Scheduler

from tests.held_provider import HeldProvider
from tests.unit.goals.support import completed, conversation_files, create, due_goals, make_runtime, scheduled, waiting


@pytest.fixture
async def setup(tmp_path):
    enabled = {"value": True}
    store = GoalStore(tmp_path / "goals")
    provider = HeldProvider()
    runtime = make_runtime(
        tmp_path, provider=provider, extensions=[GoalRunExtension(store, enabled=lambda: enabled["value"])],
    )
    controls = GoalControls(
        store, runtime, conversation_files(tmp_path), AgentProfileStore(tmp_path / "agent_profiles"),
        default_agent=lambda: "assistant",
    )
    yield store, runtime, provider, enabled, controls
    await runtime.close()


def turn_off(controls, enabled):
    enabled["value"] = False
    controls.stop_runs()


async def test_turn_off_keeps_goal_state(setup):
    store, runtime, _provider, enabled, controls = setup
    later = scheduled(store, create(store, "later"))
    asking = waiting(store, create(store, "asking"))
    turn_off(controls, enabled)
    assert store.get(later.id) == later
    assert store.get(asking.id) == asking


async def test_turn_off_marks_wake_run_interrupted(setup, tmp_path):
    store, runtime, provider, enabled, controls = setup
    goal = create(store)
    conversation_files(tmp_path).save_conversation_profile(goal.conversation_id, "assistant")
    scheduler = Scheduler(limits={"goals": 2, "routines": 2}, poll_interval=0.01, shutdown_timeout=0)
    scheduler.register(GoalWorkSource(store, runtime, enabled=lambda: enabled["value"], on_change=lambda: None))
    await scheduler.tick()
    await provider.waiting(goal.conversation_id)
    handle = runtime.active_for_conversation(goal.conversation_id)
    assert store.get(goal.id).claim.wake_id == goal.next.id
    turn_off(controls, enabled)
    assert (await handle.wait()).status == "stopped"
    current = store.get(goal.id)
    assert current.claim is None
    assert current.next.id == goal.next.id and current.next.reason == "interrupted"
    assert current.paused is False
    enabled["value"] = True
    assert [item.id for item in due_goals(store)] == [goal.id]


async def test_turn_off_stops_a_chat_turn_and_leaves_its_goal_unchanged(setup):
    store, runtime, provider, enabled, controls = setup
    goal = waiting(store, create(store))
    handle = await runtime.start(AgentRunRequest("chat", "How is it going?", None, "assistant"))
    await provider.waiting("chat")
    assert store.get(goal.id).claim is not None
    turn_off(controls, enabled)
    assert (await handle.wait()).status == "stopped"
    current = store.get(goal.id)
    assert current.claim is None and current.next == goal.next
    assert current.revision == goal.revision and current.paused is False


async def test_turn_off_reads_no_goal_files(setup, monkeypatch):
    store, runtime, provider, enabled, controls = setup
    goal = create(store)
    handle = await runtime.start(AgentRunRequest("chat", "Hi", None, "assistant"))
    await provider.waiting("chat")
    for index in range(3):
        completed(store, create(store, f"done-{index}"))
    reads: list[Path] = []
    original = Path.read_text

    def counted(path, *args, **kwargs):
        reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    turn_off(controls, enabled)
    assert all(goal.id in str(path) for path in reads)
    monkeypatch.undo()
    assert (await handle.wait()).status == "stopped"


async def test_turn_off_stops_a_run_when_an_ended_goal_file_is_unreadable(setup, tmp_path):
    store, runtime, provider, enabled, controls = setup
    ended = completed(store, create(store, "old"))
    broken = tmp_path / "goals" / "old" / "goals" / ended.id / "goal.json"
    broken.write_text("{")
    goal = create(store)
    handle = await runtime.start(AgentRunRequest("chat", "Hi", None, "assistant"))
    await provider.waiting("chat")
    turn_off(controls, enabled)
    assert (await handle.wait()).status == "stopped"
    assert store.get(goal.id).claim is None
