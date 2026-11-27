"""Routine adapter behavior at the shared AgentRuntime boundary."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from agents import AgentProfile, AgentProfileStore
from agent_runtime import RunResult
from agent_core import ExecutionResult, ToolLoopError
from events import FileOutputPayload
from llm import TokenUsage
from routine_runner import TaskExecutor
from routines import Routine, Run, Task, TaskResult


def prepared(tmp_path):
    store, runtime, handle = MagicMock(), MagicMock(), MagicMock()
    store.get_run.return_value = Run(id="workflow-run", routine_id="routine")
    store.get_routine.return_value = Routine(id="routine", description="Routine purpose")
    task = Task(id="task", routine_id="routine", description="Task", instruction="Do the task", agent_profile="profile")
    task_result = TaskResult(id="result", run_id="workflow-run", task_id="task")
    runtime.start = AsyncMock(return_value=handle)
    handle.run_id = "agent-run"
    handle.wait = AsyncMock(return_value=RunResult(
        "agent-run", "routines/routine/workflow-run/result", ExecutionResult("success", "completed"), TokenUsage(),
        (FileOutputPayload(type="file_output", filename="proof.txt", content_type="text/plain", path="/proof.txt"),), (),
    ))
    profiles = AgentProfileStore(tmp_path / "agent_profiles")
    profiles.save(AgentProfile(id="profile", name="Profile", model="model"))
    return TaskExecutor(store, runtime, profiles), task_result, task, store, runtime, handle


async def test_run_uses_shared_runtime_and_maps_result_and_files(tmp_path):
    executor, result, task, store, runtime, handle = prepared(tmp_path)
    assert await executor.run(result, task) == ("completed", ["/proof.txt"])
    request = runtime.start.await_args.args[0]
    assert "Routine purpose" in request.message and "Do the task" in request.message
    assert request.policy.agent_name == "TASK_AGENT"
    assert request.policy.conversation_lifetime == "run"
    assert not request.policy.restore_skills and not request.policy.persist_skills and not request.policy.include_memory
    store.set_agent_run.assert_called_once_with("result", conversation_id=request.conversation_id, agent_run_id="agent-run")
    handle.cancel.assert_not_called()


async def test_run_raises_typed_execution_failure(tmp_path):
    executor, result, task, store, runtime, handle = prepared(tmp_path)
    handle.wait.return_value = RunResult("agent-run", "conversation", ExecutionResult("error", error="provider failed"), TokenUsage(), (), ())
    with pytest.raises(ToolLoopError, match="provider failed"):
        await executor.run(result, task)


async def test_routine_cancellation_explicitly_cancels_owned_run_and_awaits_cleanup(tmp_path):
    executor, result, task, store, runtime, handle = prepared(tmp_path)
    started = asyncio.Event()
    completion = handle.wait.return_value
    calls = 0

    async def wait():
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await asyncio.Event().wait()
        return completion

    handle.wait.side_effect = wait
    owner = asyncio.create_task(executor.run(result, task))
    await started.wait()
    owner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await owner
    handle.cancel.assert_called_once_with()
    assert calls == 2


async def test_failed_run_metadata_write_cancels_owned_execution(tmp_path):
    executor, result, task, store, runtime, handle = prepared(tmp_path)
    store.set_agent_run.side_effect = RuntimeError("store failed")
    with pytest.raises(RuntimeError, match="store failed"):
        await executor.run(result, task)
    handle.cancel.assert_called_once_with()
    handle.wait.assert_awaited_once()


@pytest.mark.parametrize("profile", [None, "missing"])
async def test_run_rejects_missing_profile_configuration(profile, tmp_path):
    executor, result, _task, _store, runtime, _handle = prepared(tmp_path)
    task = Task(routine_id="routine", description="Task", instruction="Work", agent_profile=profile)
    with pytest.raises(RuntimeError, match="no agent_profile" if profile is None else "not found"):
        await executor.run(result, task)
    runtime.start.assert_not_awaited()
