"""Durable wake admission and goal run ownership through the shared scheduler."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from agent_core import ExecutionResult
from agent_runtime import AgentRunRequest, AgentRuntime, RunSession
from goals import GoalRunExtension, GoalStep
from goals import GoalStore, GoalWorkSource
from scheduling import Scheduler

from tests.short_waits import short_waits
from tests.unit.goals.support import choose, conversation_files, create, due_goals, failed, make_runtime, scheduled, with_plan


class GoalRunner:
    def __init__(self) -> None:
        self.requests: list[AgentRunRequest] = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.result = ExecutionResult("success", output="I have completed everything.")

    async def run(self, request: AgentRunRequest, session: RunSession) -> ExecutionResult:
        self.requests.append(request)
        self.entered.set()
        await self.release.wait()
        if session.stop_event.is_set():
            return ExecutionResult("stopped")
        return self.result


@pytest.fixture
def store(tmp_path: Path) -> GoalStore:
    return GoalStore(tmp_path / "goals")


def make_scheduler(store: GoalStore, runtime: AgentRuntime, enabled=lambda: True) -> Scheduler:
    scheduler = Scheduler(limits={"goals": 2, "routines": 2}, poll_interval=0.01, shutdown_timeout=0)
    scheduler.register(GoalWorkSource(store, runtime, enabled=enabled, on_change=lambda: None))
    return scheduler


async def test_final_text_never_completes_the_goal_and_the_goal_waits(tmp_path: Path, store: GoalStore) -> None:
    goal = create(store, "goal-chat")
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    scheduler = make_scheduler(store, runtime)
    try:
        await scheduler.tick()
        handle = runtime.active_for_conversation(goal.conversation_id)
        assert handle is not None
        await handle.wait()
        await scheduler.tick()
        current = store.get(goal.id)
        assert current.next.kind == "wait" and current.next.question_ids == []
        assert current.claim is None
        assert current.last_run_id == handle.run_id
        assert len(runner.requests) == 1
        trigger = runner.requests[0].trigger
        assert trigger is not None and trigger.goal_id == goal.id
        assert trigger.wake_id == goal.next.id and trigger.reason == "planned"
    finally:
        await runtime.close()


async def test_wake_run_names_the_step_in_progress(tmp_path: Path, store: GoalStore) -> None:
    goal = with_plan(store, create(store, "goal-chat"),
                     GoalStep(id="guests", title="Collect the guest list", status="done"),
                     GoalStep(id="book", title="Book the park pavilion", status="in_progress"))
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    try:
        await make_scheduler(store, runtime).tick()
        await runtime.active_for_conversation(goal.conversation_id).wait()
        trigger = runner.requests[0].trigger
        assert trigger.step == "Book the park pavilion"
        assert runner.requests[0].message == "Book the park pavilion"
    finally:
        await runtime.close()


async def test_busy_chat_keeps_the_wake_and_runs_once_when_free(tmp_path: Path, store: GoalStore) -> None:
    goal = create(store, "goal-chat")
    runner = GoalRunner()
    runner.release.clear()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: False)])
    scheduler = make_scheduler(store, runtime)
    try:
        user = await runtime.start(AgentRunRequest(goal.conversation_id, "hello", None, "profile"))
        await runner.entered.wait()
        await scheduler.tick()
        assert store.get(goal.id).next == goal.next
        assert store.get(goal.id).claim is None
        runner.release.set()
        await user.wait()
        await runtime.close()
        runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
        scheduler = make_scheduler(store, runtime)
        await asyncio.gather(scheduler.tick(), scheduler.tick())
        handle = runtime.active_for_conversation(goal.conversation_id)
        if handle is not None:
            await handle.wait()
        assert len(runner.requests) == 2
        assert store.get(goal.id).next.kind == "wait"
    finally:
        runner.release.set()
        await runtime.close()


async def test_pause_after_admission_stops_the_run_and_keeps_the_wake(tmp_path: Path, store: GoalStore) -> None:
    goal = create(store, "goal-chat")
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    try:
        await make_scheduler(store, runtime).tick()
        handle = runtime.active_for_conversation(goal.conversation_id)
        assert handle is not None
        store.pause(goal.id)
        result = await handle.wait()
        assert result.status == "stopped"
        assert runner.requests == []
        current = store.get(goal.id)
        assert current.paused and current.claim is None
        assert current.next.id == goal.next.id and current.next.reason == "interrupted"
    finally:
        await runtime.close()


async def test_future_wake_and_disabled_feature_do_not_dispatch(tmp_path: Path, store: GoalStore, time_machine) -> None:
    due = datetime.now(timezone.utc) + timedelta(hours=1)
    goal = scheduled(store, create(store, "goal-chat"), at=due.isoformat())
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    enabled = False
    scheduler = make_scheduler(store, runtime, enabled=lambda: enabled)
    try:
        time_machine.move_to(due + timedelta(seconds=1))
        await scheduler.tick()
        assert store.get(goal.id).claim is None
        enabled = True
        time_machine.move_to(due - timedelta(seconds=1))
        await scheduler.tick()
        assert runner.requests == []
        time_machine.move_to(due + timedelta(seconds=1))
        await scheduler.tick()
        handle = runtime.active_for_conversation(goal.conversation_id)
        assert handle is not None
        await handle.wait()
        assert len(runner.requests) == 1
    finally:
        await runtime.close()


async def test_scheduler_does_not_claim_due_goals_while_goals_are_off(tmp_path: Path, store: GoalStore) -> None:
    goal = create(store, "goal-chat")
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    scheduler = make_scheduler(store, runtime, enabled=lambda: False)
    try:
        await scheduler.tick()
        await scheduler.tick()
        assert runtime.active_for_conversation(goal.conversation_id) is None
        assert store.get(goal.id).claim is None
        assert store.get(goal.id) == goal
        assert runner.requests == []
    finally:
        await runtime.close()


async def test_continue_chosen_during_a_run_runs_again_after_it(tmp_path: Path, store: GoalStore) -> None:
    goal = with_plan(store, create(store, "goal-chat"))
    runner = GoalRunner()
    runner.release.clear()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    scheduler = make_scheduler(store, runtime)
    try:
        await scheduler.tick()
        first = runtime.active_for_conversation(goal.conversation_id)
        assert first is not None
        await runner.entered.wait()
        claim = store.get(goal.id).claim
        choose(store, goal, claim.id, action="continue")
        await scheduler.tick()
        assert len(runner.requests) == 1
        runner.release.set()
        await first.wait()
        await scheduler.tick()
        second = runtime.active_for_conversation(goal.conversation_id)
        assert second is not None
        await second.wait()
        assert len(runner.requests) == 2
        assert runner.requests[1].trigger.wake_id != goal.next.id
    finally:
        runner.release.set()
        await runtime.close()


async def test_shutdown_leaves_claim_for_recovery_to_rerun_the_wake(tmp_path: Path, store: GoalStore) -> None:
    goal = create(store, "goal-chat")
    runner = GoalRunner()
    runner.release.clear()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    await make_scheduler(store, runtime).tick()
    await runner.entered.wait()
    with short_waits():
        await runtime.close()
    assert store.get(goal.id).claim is not None
    restarted = GoalStore(tmp_path / "goals")
    recovered = restarted.recover_claims()
    assert len(recovered) == 1
    assert recovered[0].next.id == goal.next.id
    assert recovered[0].next.reason == "interrupted"
    assert restarted.recover_claims() == []
    assert [item.id for item in due_goals(restarted)] == [goal.id]


async def test_recover_then_run_tells_the_agent_it_was_interrupted(tmp_path: Path, store: GoalStore) -> None:
    goal = create(store, "goal-chat")
    claimed = store.claim(goal.id, goal.next.id, "lost")
    assert claimed is not None
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    try:
        GoalWorkSource(store, runtime, enabled=lambda: True, on_change=lambda: None).recover()
        await make_scheduler(store, runtime).tick()
        await runtime.active_for_conversation(goal.conversation_id).wait()
        assert runner.requests[0].trigger.reason == "interrupted"
    finally:
        await runtime.close()


async def test_failed_run_sets_error_and_is_not_retried_by_itself(tmp_path: Path, store: GoalStore, time_machine) -> None:
    goal = create(store, "goal-chat")
    runner = GoalRunner()
    runner.result = ExecutionResult("error", error="Provider unavailable")
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    scheduler = make_scheduler(store, runtime)
    try:
        await scheduler.tick()
        handle = runtime.active_for_conversation(goal.conversation_id)
        assert handle is not None
        await handle.wait()
        time_machine.move_to(datetime.now(timezone.utc) + timedelta(days=30))
        await scheduler.tick()
        current = store.get(goal.id)
        assert current.next.kind == "error"
        assert current.next.message == "Provider unavailable"
        assert len(runner.requests) == 1
    finally:
        await runtime.close()


async def test_retry_runs_again_with_the_retry_reason(tmp_path: Path, store: GoalStore) -> None:
    goal = failed(store, create(store, "goal-chat"))
    store.run(goal.id)
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    try:
        await make_scheduler(store, runtime).tick()
        await runtime.active_for_conversation(goal.conversation_id).wait()
        assert runner.requests[0].trigger.reason == "retry"
    finally:
        await runtime.close()


async def test_admission_conflict_releases_the_same_wake(tmp_path: Path, store, monkeypatch):
    from agent_runtime import RunConflictError

    goal = create(store, "goal-chat")
    runtime = make_runtime(GoalRunner(), tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])

    async def conflict(_request):
        raise RunConflictError("The user started a turn")

    monkeypatch.setattr(runtime, "start", conflict)
    try:
        await make_scheduler(store, runtime).tick()
        current = store.get(goal.id)
        assert current.next == goal.next
        assert current.claim is None
        assert current.revision == goal.revision
    finally:
        await runtime.close()


async def test_admission_failure_sets_error(tmp_path: Path, store, monkeypatch):
    goal = create(store, "goal-chat")
    runtime = make_runtime(GoalRunner(), tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])

    async def broken(_request):
        raise RuntimeError("No model configured")

    monkeypatch.setattr(runtime, "start", broken)
    try:
        await make_scheduler(store, runtime).tick()
        current = store.get(goal.id)
        assert current.next.kind == "error" and current.next.message == "No model configured"
        assert current.claim is None
    finally:
        await runtime.close()


async def test_wake_runs_use_the_chat_saved_profile_at_each_wake(tmp_path: Path, store: GoalStore) -> None:
    conversation_files(tmp_path).save_conversation_profile("goal-chat", "first-agent")
    goal = with_plan(store, create(store, "goal-chat"))
    runner = GoalRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    scheduler = make_scheduler(store, runtime)
    try:
        await scheduler.tick()
        await runtime.active_for_conversation(goal.conversation_id).wait()
        await asyncio.gather(*(entry.completion for entry in scheduler.active("goals")))
        store.claim_for_turn(goal.id, "turn")
        choose(store, goal, "turn", action="continue")
        store.finish_run(goal.id, "turn", "run-turn", "success")
        conversation_files(tmp_path).save_conversation_profile("goal-chat", "second-agent")
        await scheduler.tick()
        await runtime.active_for_conversation(goal.conversation_id).wait()
        assert [request.profile_id for request in runner.requests] == ["first-agent", "second-agent"]
    finally:
        await runtime.close()


class MissingProfileRunner(GoalRunner):
    async def run(self, request: AgentRunRequest, session: RunSession) -> ExecutionResult:
        self.requests.append(request)
        raise ValueError(f"Agent profile '{request.profile_id}' not found")


async def test_wake_run_with_a_deleted_profile_sets_error(tmp_path: Path, store: GoalStore) -> None:
    conversation_files(tmp_path).save_conversation_profile("goal-chat", "deleted-agent")
    goal = with_plan(store, create(store, "goal-chat"))
    runner = MissingProfileRunner()
    runtime = make_runtime(runner, tmp_path, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    try:
        await make_scheduler(store, runtime).tick()
        handle = runtime.active_for_conversation(goal.conversation_id)
        if handle is not None:
            await handle.wait()
        current = store.get(goal.id)
        assert [request.profile_id for request in runner.requests] == ["deleted-agent"]
        assert current.next.kind == "error"
        assert "deleted-agent" in current.next.message
        assert current.claim is None
    finally:
        await runtime.close()
