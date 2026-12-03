"""Goals and routines use one scheduler with real disk stores and runtime."""
import asyncio
from datetime import datetime, timedelta, timezone

from goals import GoalChoice, GoalStep, GoalStore, GoalWorkSource
from scheduling import Scheduler
from routine_runner import TaskExecutor
from routines import RoutineWorkSource
from tests.short_waits import short_waits
from tests.unit.goals.support import due_goals

from ._support import reply


def make_scheduler(h, tmp_path, *, capacity=1, enabled=lambda: True):
    store = h.goals
    scheduler = Scheduler(limits={"goals": capacity, "routines": capacity}, poll_interval=0.01, shutdown_timeout=0)
    scheduler.register(GoalWorkSource(store, h.manager, enabled=enabled, on_change=lambda: None))
    routines = RoutineWorkSource(h.store, TaskExecutor(h.store, h.manager, h.profiles), h.config.routines, max_concurrent=capacity, notifier=None)
    scheduler.register(routines)
    return store, scheduler, routines


async def eventually(condition):
    async with asyncio.timeout(3):
        while not condition():
            await asyncio.sleep(0.01)


async def test_goal_wakes_at_their_limit_do_not_delay_a_due_routine(harness, tmp_path):
    h = harness
    h.profile()
    store, scheduler, routines = make_scheduler(h, tmp_path)
    h.goal('goal-1', 'First goal', 'leaf')
    h.goal('goal-2', 'Second goal', 'leaf')
    routine = h.store.create_routine('Routine')
    h.store.create_tasks(routine.id, [{"description": 'Task', "instruction": 'Run routine', "agent_profile": 'leaf'}])
    run = h.store.queue_run(routine.id)
    entered, release = asyncio.Queue(), asyncio.Queue()

    async def hold(request):
        entered.put_nowait(request)
        await release.get()
        yield reply('Done')

    h.provider.plan('leaf', hold, hold, hold)
    try:
        await scheduler.tick()
        await asyncio.wait_for(entered.get(), 3)
        await asyncio.wait_for(entered.get(), 3)
        assert h.manager.active_for_conversation('goal-1') is not None
        assert h.manager.active_for_conversation('goal-2') is None
        assert routines.status['active_tasks'] == 1
        release.put_nowait(True)
        release.put_nowait(True)
        await h.manager.active_for_conversation('goal-1').wait()
        await eventually(lambda: h.store.get_run(run.id).status == 'completed')
        async with asyncio.timeout(3):
            while (second := h.manager.active_for_conversation('goal-2')) is None:
                await asyncio.sleep(0)
                await scheduler.tick()
        await asyncio.wait_for(entered.get(), 3)
        release.put_nowait(True)
        await second.wait()
        assert len(h.provider.requests) == 3
    finally:
        for _ in range(3):
            release.put_nowait(True)
        await scheduler.stop()


async def test_broken_goal_file_with_goals_off_still_runs_a_routine(harness, tmp_path):
    h = harness
    h.profile()
    goal = h.goal('broken', 'A goal whose file breaks', 'leaf')
    (h.files.root / 'broken' / 'goals' / goal.id / 'goal.json').write_text('{')
    store, scheduler, _routines = make_scheduler(h, tmp_path, enabled=lambda: False)
    routine = h.store.create_routine('Routine')
    h.store.create_tasks(routine.id, [{"description": 'Task', "instruction": 'Run routine', "agent_profile": 'leaf'}])
    run = h.store.queue_run(routine.id)
    h.provider.plan('leaf', reply('Routine checked'))
    try:
        store.load()
        await scheduler.start()
        for _ in range(100):
            if h.store.get_run(run.id).status == 'completed':
                break
            await asyncio.sleep(0.02)
        assert h.store.get_run(run.id).status == 'completed'
    finally:
        await scheduler.stop()


async def test_archived_goal_never_wakes(harness, tmp_path, time_machine):
    h = harness
    h.profile()
    store, scheduler, _ = make_scheduler(h, tmp_path)
    goal = h.goal('archived-goal', 'Review the report', 'leaf')
    store.archive_conversation('archived-goal', lambda: h.files.archive_conversation('archived-goal'))
    try:
        time_machine.move_to(datetime.now(timezone.utc) + timedelta(days=1))
        await scheduler.tick()
        assert h.manager.active_for_conversation('archived-goal') is None
        assert store.get(goal.id) is None
        assert h.provider.requests == []
    finally:
        await scheduler.stop()


async def test_shared_start_recovers_interrupted_goal_and_routine_from_disk(harness, tmp_path):
    h = harness
    h.profile()
    store, scheduler, routines = make_scheduler(h, tmp_path, capacity=2)
    goal = h.goal('interrupted', 'Check the prior action', 'leaf')
    store.claim(goal.id, goal.next.id, 'old-process', datetime.now(timezone.utc))
    routine = h.store.create_routine('Interrupted routine')
    h.store.create_tasks(routine.id, [{"description": 'Task', "instruction": 'Resume work', "agent_profile": 'leaf'}])
    run = h.store.queue_run(routine.id)
    h.store.mark_task_result_running(h.store.get_task_results(run.id)[0].id)
    entered, release = asyncio.Queue(), asyncio.Event()

    async def hold(request):
        entered.put_nowait(request)
        await release.wait()
        yield reply('Recovered')

    h.provider.plan('leaf', hold, hold)
    try:
        await scheduler.start()
        await asyncio.wait_for(entered.get(), 3)
        await asyncio.wait_for(entered.get(), 3)
        handle = h.manager.active_for_conversation('interrupted')
        assert handle is not None
        assert routines.status['active_tasks'] == 1
        assert store.get(goal.id).claim.id != 'old-process'
        assert store.get(goal.id).next.reason == 'interrupted'
        assert any('The last run was interrupted' in str(request['messages']) for request in h.provider.requests)
        release.set()
        await handle.wait()
        await eventually(lambda: h.store.get_run(run.id).status == 'completed')
        assert len(h.provider.requests) == 2
    finally:
        release.set()
        await scheduler.stop()


async def test_recurring_routine_and_goal_use_the_same_clock(harness, tmp_path, time_machine):
    h = harness
    h.profile()
    store, scheduler, routines = make_scheduler(h, tmp_path, capacity=2)
    future = datetime.now(timezone.utc) + timedelta(days=2)
    goal = h.goal('future-goal', 'Review tomorrow', 'leaf')
    goal = store.update(goal.id, goal.revision, plan=[GoalStep(id='report', title='Read report', status='in_progress')])
    store.claim_for_turn(goal.id, 'setup')
    store.choose(goal.id, GoalChoice.model_validate({'action': 'schedule', 'at': future.isoformat(), 'note': 'Wait for report.'}),
                 claim_id='setup', expected_revision=goal.revision)
    store.finish_run(goal.id, 'setup', 'setup-run', 'success')
    routine = h.store.create_routine('Daily digest', cron='0 9 * * *', timezone='America/Chicago')
    h.store.create_tasks(routine.id, [{"description": 'Digest', "instruction": 'Review results', "agent_profile": 'leaf'}])
    h.provider.plan('leaf', reply('Reviewed'), reply('Digest ready'))
    try:
        time_machine.move_to(future)
        await scheduler.tick()
        handle = h.manager.active_for_conversation('future-goal')
        assert handle is not None
        assert routines.status['active_tasks'] == 1
        await handle.wait()
        await eventually(lambda: [run.status for run in h.store.get_routine_runs(routine.id)] == ['completed'])
        assert len(h.provider.requests) == 2
    finally:
        await scheduler.stop()


async def test_pausing_routine_source_does_not_pause_goal_work(harness, tmp_path):
    h = harness
    h.profile()
    store, scheduler, routines = make_scheduler(h, tmp_path)
    h.goal('goal', 'Review report', 'leaf')
    routine = h.store.create_routine('Routine')
    h.store.create_tasks(routine.id, [{"description": 'Task', "instruction": 'Do task', "agent_profile": 'leaf'}])
    run = h.store.queue_run(routine.id)
    h.provider.plan('leaf', reply('Goal checked'), reply('Routine checked'))
    routines.pause()
    try:
        await scheduler.tick()
        await h.manager.active_for_conversation('goal').wait()
        assert h.store.get_run(run.id).status == 'pending'
        assert routines.status['active_tasks'] == 0
        routines.resume()
        await scheduler.tick()
        await eventually(lambda: h.store.get_run(run.id).status == 'completed')
    finally:
        await scheduler.stop()


async def test_scheduler_shutdown_preserves_goal_claim_for_runtime_restart(harness, tmp_path):
    h = harness
    h.profile()
    store, scheduler, _ = make_scheduler(h, tmp_path)
    goal = h.goal('interrupted-goal', 'Check prior action before repeating', 'leaf')
    entered = asyncio.Event()

    async def hold(_request):
        entered.set()
        await asyncio.Event().wait()
        yield reply('Unreachable')

    h.provider.plan('leaf', hold)
    await scheduler.tick()
    await asyncio.wait_for(entered.wait(), 3)
    await scheduler.stop()
    assert store.get(goal.id).claim is not None
    with short_waits(50):
        await h.manager.close()
    restored = GoalStore(h.files.root)
    assert restored.get(goal.id).claim is not None
    assert len(restored.recover_claims()) == 1
    recovered = restored.get(goal.id)
    assert recovered.claim is None
    assert recovered.next.id == goal.next.id and recovered.next.reason == 'interrupted'
    assert [item.id for item in due_goals(restored)] == [goal.id]
    assert restored.recover_claims() == []
