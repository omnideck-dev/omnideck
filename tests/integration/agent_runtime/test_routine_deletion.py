"""Delete through HTTP while real routine executions still own their records."""

import asyncio
import json
import shutil
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from agent_core import get_execution_context
from scheduling import Scheduler
from routines import RoutineStore, RoutineService, RoutineWorkSource, TaskExecutor
from skills import SkillRecord
from tests.e2e._protocol import call_tool, say

from tests.provider_clients import ListsNoModels

from ._support import SAME_ORIGIN, app_for, call, fake_api, reply


class SpawnTree(ListsNoModels):
    def __init__(self, command: str) -> None:
        self.command = command

    async def chat_stream(self, *, model, messages, **_kwargs):
        if any(message["role"] == "tool" for message in messages):
            yield reply(f"{model} completed")
        elif model == "root" and "finish dependent" in json.dumps(messages):
            yield reply("dependent finished")
        elif model == "leaf":
            yield reply(calls=[call("run_bash_cmd", cmd=self.command)])
        else:
            child = "branch" if model == "root" else "leaf"
            yield reply(calls=[
                call("spawn_agent", profile=child, agent_name=child.upper(), instructions=f"{child} work"),
            ])


class SlowShell:
    def __init__(self) -> None:
        self.entered, self.cleaning = asyncio.Queue(), asyncio.Queue()
        self.release_cleanup = asyncio.Event()
        self.finished = set()
        self._start = asyncio.create_subprocess_exec

    async def start(self, *args, **kwargs):
        context = get_execution_context()
        process = await self._start(*args, **kwargs)
        self.entered.put_nowait(context)
        return SlowProcess(process, self, context)


class SlowProcess:
    def __init__(self, process, shell, context) -> None:
        self._process, self._shell, self._context = process, shell, context

    def __getattr__(self, name):
        return getattr(self._process, name)

    async def wait(self):
        code = await self._process.wait()
        if code == 0:
            self._shell.finished.add(self._context.conversation_id)
        else:
            self._shell.cleaning.put_nowait(self._context)
            await self._shell.release_cleanup.wait()
        return code


async def _runner_status(client) -> dict:
    return await (await client.get("/api/runner/status")).json()


async def _run_is_active(client, run_id: str) -> bool:
    response = await client.get(f"/api/chat/runs/{run_id}/events")
    response.close()
    return response.status == 200


@pytest.mark.parametrize("target", ["routine", "run"])
async def test_deletion_awaits_owned_trees_and_preserves_unrelated_work(harness, aiohttp_server, monkeypatch, tmp_path, target):
    h = harness
    go = tmp_path / "go"
    h.api = SpawnTree(f"until [ -e {go} ]; do sleep 0.02; done")
    shell = SlowShell()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", shell.start)
    h.skills.save(SkillRecord(id="shell", name="Shell", prompt="Run commands.", tool_categories=["coding"]))
    h.settings.save({"setup_complete": True})
    h.profile("root", allow_spawn=True)
    h.profile("branch", allow_spawn=True)
    h.profile("leaf", skills=["shell"])
    routine = h.store.create_routine("delete target")
    first = h.store.create_tasks(routine.id, [{"description": "one", "instruction": "spawn work", "agent_profile": "root"}])[0]
    h.store.create_tasks(routine.id, [{"description": "two", "instruction": "spawn work", "agent_profile": "root"}])
    pending = h.store.create_tasks(routine.id, [{
        "description": "dependent", "instruction": "finish dependent", "agent_profile": "root", "depends_on": [first.id],
    }])[0]
    runs = [h.store.queue_run(routine.id) for _ in range(2)]
    other = h.store.create_routine("unrelated")
    h.store.create_tasks(other.id, [{"description": "other", "instruction": "spawn work", "agent_profile": "root"}])
    other_run = h.store.queue_run(other.id)
    h.config.scheduling.max_concurrent["routines"] = 6
    h.config.scheduling.poll_interval = 0.05
    h.config.scheduling.shutdown_timeout = 0
    deletion = None
    duplicate = None
    async with TestClient(TestServer(await app_for(h, aiohttp_server)), headers=SAME_ORIGIN) as client:
        try:
            contexts = [await asyncio.wait_for(shell.entered.get(), 5) for _ in range(5)]
            affected_runs = runs if target == "routine" else runs[:1]
            affected = {
                result.conversation_id for run in affected_runs for result in h.store.get_task_results(run.id)
                if result.conversation_id
            }
            run_ids = {
                result.conversation_id: result.agent_run_id for run in [*runs, other_run]
                for result in h.store.get_task_results(run.id) if result.conversation_id
            }
            survivors = {context.conversation_id for context in contexts} - affected
            assert len(affected) == len(affected_runs) * 2 and len(survivors) == 5 - len(affected)

            folders = {h.files.conversation_dir(conversation): conversation for conversation in affected}
            deleted_histories = []
            rmtree = shutil.rmtree

            def checked_rmtree(path, *args, **kwargs):
                conversation = folders.get(Path(path))
                if conversation is not None:
                    # These checks run at the exact destructive boundary, while the
                    # real event files still exist and can prove cleanup ordering.
                    assert h.store.get_routine(routine.id) is not None
                    assert all(h.store.get_run(run.id) is not None for run in affected_runs)
                    ends = [event for event in h.files.load_events(conversation) if event["type"] == "agent_completed"]
                    assert len(ends) == 3
                    assert all(event["status"] == "stopped" for event in ends)
                    deleted_histories.append(conversation)
                return rmtree(path, *args, **kwargs)

            monkeypatch.setattr(shutil, "rmtree", checked_rmtree)
            path = f"/api/routines/{routine.id}"
            if target == "run":
                path += f"/runs/{runs[0].id}"
            deletion = asyncio.create_task(client.delete(path))
            cancelled = [await asyncio.wait_for(shell.cleaning.get(), 5) for _ in affected]
            assert {context.conversation_id for context in cancelled} == affected
            assert not deletion.done()
            assert h.store.get_routine(routine.id) is not None
            assert all(h.store.get_run(run.id) is not None for run in runs)

            duplicate = asyncio.create_task(client.delete(path))
            await asyncio.sleep(0.05)
            assert not duplicate.done()

            # Exercise admission while deletion is suspended: newly queued runs
            # of a deleting routine, and newly ready tasks of a deleting run.
            if target == "routine":
                late_run = h.store.queue_run(routine.id)
            else:
                result = next(r for r in h.store.get_task_results(runs[0].id) if r.task_id == first.id)
                h.store.mark_task_result_completed(result.id, "dependency satisfied during cleanup")
            await asyncio.sleep(0.25)
            assert shell.entered.empty()
            if target == "routine":
                assert all(result.status == "pending" for result in h.store.get_task_results(late_run.id))
            else:
                assert next(r for r in h.store.get_task_results(runs[0].id) if r.task_id == pending.id).status == "pending"

            shell.release_cleanup.set()
            response = await asyncio.wait_for(deletion, 5)
            assert response.status == 200
            assert (await asyncio.wait_for(duplicate, 5)).status == 200
            assert sorted(deleted_histories) == sorted(affected)
            assert (await _runner_status(client))["active_tasks"] == len(survivors)
            assert not shell.finished
            assert all([await _run_is_active(client, run_ids[c]) for c in survivors])
            assert not any([await _run_is_active(client, run_ids[c]) for c in affected])
            assert all(not h.files.load_events(c) for c in affected)
            if target == "routine":
                assert h.store.get_routine(routine.id) is None
                assert h.store.get_routine_runs(routine.id) == []
            else:
                assert h.store.get_routine(routine.id) is not None
                assert h.store.get_run(runs[0].id) is None
                assert h.store.get_run(runs[1].id) is not None
            assert h.store.get_run(other_run.id) is not None

            go.touch()
            surviving_runs = [other_run] if target == "routine" else [runs[1], other_run]
            async with asyncio.timeout(5):
                while any(
                    result.status != "completed" for run in surviving_runs for result in h.store.get_task_results(run.id)
                ) or (await _runner_status(client))["active_tasks"]:
                    await asyncio.sleep(0.02)
            assert shell.finished == survivors
        finally:
            shell.release_cleanup.set()
            go.touch()
            if deletion is not None:
                await deletion
            if duplicate is not None:
                await duplicate


async def test_shutdown_waits_for_cleanup_already_started_by_deletion(harness, monkeypatch):
    h = harness
    h.api = fake_api()
    entered, cleaning, release = (asyncio.Event() for _ in range(3))

    async def delayed_cleanup() -> str:
        """Keep cancellation cleanup open while runner shutdown begins."""
        entered.set()
        try:
            await asyncio.Event().wait()
            return "unreachable"
        finally:
            cleaning.set()
            await release.wait()

    h.skill("cleanup", delayed_cleanup)
    h.profile(skills=["cleanup"])
    routine = h.store.create_routine("delete during shutdown")
    h.store.create_tasks(routine.id, [{"description": "hold", "instruction": call_tool("delayed_cleanup"), "agent_profile": "leaf"}])
    run = h.store.queue_run(routine.id)
    scheduler = Scheduler(limits={"routines": 4}, poll_interval=5, shutdown_timeout=0)
    runner = RoutineWorkSource(h.store, TaskExecutor(h.store, h.manager, h.profiles), h.config.routines, max_concurrent=4, notifier=None)
    scheduler.register(runner)
    service = RoutineService(h.store, runner)
    await scheduler.tick()
    await asyncio.wait_for(entered.wait(), 5)
    conversation = h.store.get_task_results(run.id)[0].conversation_id
    deletion = asyncio.create_task(service.delete_routine(routine.id))
    shutdown = None
    try:
        await asyncio.wait_for(cleaning.wait(), 5)
        shutdown = asyncio.create_task(scheduler.stop())
        await asyncio.sleep(0.05)
        assert not deletion.done()
        assert not shutdown.done()
        assert h.store.get_run(run.id) is not None
    finally:
        release.set()
        await asyncio.wait_for(deletion, 5)
        if shutdown is not None:
            await asyncio.wait_for(shutdown, 5)
    assert conversation in h.exited_conversations
    assert not h.files.load_events(conversation)
    assert h.store.get_routine(routine.id) is None


@pytest.mark.parametrize("target", ["routine", "run"])
async def test_store_deletes_history_and_preserves_references_for_retry(harness, monkeypatch, tmp_path, target):
    """The storage API cascades active/archived history without returning cleanup work."""
    h = harness
    h.api = fake_api()
    h.profile()
    routine = h.store.create_routine("persistent owner")
    h.store.create_tasks(routine.id, [{"description": "one", "instruction": say("first history"), "agent_profile": "leaf"}])
    h.store.create_tasks(routine.id, [{"description": "two", "instruction": say("second history"), "agent_profile": "leaf"}])
    runs = [h.store.queue_run(routine.id) for _ in range(2)]
    executor = TaskExecutor(h.store, h.manager, h.profiles)
    tasks = {task.id: task for task in h.store.list_tasks(routine.id)}
    for run in runs:
        for result in h.store.get_task_results(run.id):
            await executor.run(result, tasks[result.task_id])
    conversations = [r.conversation_id for run in runs for r in h.store.get_task_results(run.id)]
    assert all(h.files.load_events(c) for c in conversations)
    assert h.files.archive_conversation(conversations[0])
    affected = conversations if target == "routine" else conversations[:2]
    identifier = routine.id if target == "routine" else runs[0].id

    def fail_second_history(conversation_id):
        assert all(h.store.get_run(run.id) is not None for run in runs)
        if conversation_id == affected[1]:
            raise OSError("history storage unavailable")
        return h.files.delete_conversation(conversation_id)

    failing = RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=fail_second_history)
    with pytest.raises(OSError, match="history storage unavailable"):
        getattr(failing, f"delete_{target}")(identifier)
    assert h.store.get_routine(routine.id) is not None
    assert all(h.store.get_run(run.id) is not None for run in runs)
    assert h.files.load_events(affected[1])

    reopened = RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=h.files.delete_conversation)
    assert getattr(reopened, f"delete_{target}")(identifier) is None
    for conversation in affected:
        assert not (h.files.root / conversation).exists()
        assert not (h.files.root / "_archived" / conversation).exists()
    if target == "run":
        assert reopened.get_routine(routine.id) is not None
        assert reopened.get_run(runs[1].id) is not None
        assert all(h.files.load_events(c) for c in conversations[2:])
    else:
        assert reopened.get_routine(routine.id) is None


@pytest.mark.parametrize("enabled", [False, True], ids=["disabled", "before-readiness"])
@pytest.mark.parametrize("target", ["routine", "run"])
async def test_http_deletion_service_is_available_without_a_started_scheduler(harness, aiohttp_server, enabled, target):
    """Startup composes the service even when the background loop cannot start yet."""
    h = harness
    h.api = fake_api()
    h.config.routines.enabled = enabled
    h.profile()
    routine = h.store.create_routine("completed history")
    task = h.store.create_tasks(routine.id, [{"description": "one", "instruction": say("stored output"), "agent_profile": "leaf"}])[0]
    run = h.store.queue_run(routine.id)
    await TaskExecutor(h.store, h.manager, h.profiles).run(h.store.get_task_results(run.id)[0], task)
    conversation = h.store.get_task_results(run.id)[0].conversation_id
    assert h.files.load_events(conversation)
    async with TestClient(TestServer(await app_for(h, aiohttp_server)), headers=SAME_ORIGIN) as client:
        status = await _runner_status(client)
        assert not status["running"]
        assert status["max_concurrent"] == (4 if enabled else 0)
        path = f"/api/routines/{routine.id}"
        if target == "run":
            path += f"/runs/{run.id}"
        assert (await client.delete(path)).status == 200
    assert h.store.get_run(run.id) is None
    assert not h.files.load_events(conversation)
