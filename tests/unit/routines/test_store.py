"""The file-backed routine store."""

from datetime import datetime, timezone

import pytest

from conversations import ConversationFiles
from routines import RoutineStore


@pytest.fixture
def clock(time_machine):
    time_machine.move_to(datetime(2026, 7, 1, 8, 55, tzinfo=timezone.utc), tick=False)
    return time_machine


@pytest.fixture
def history(tmp_path):
    return ConversationFiles(tmp_path / "conversations")


@pytest.fixture
def store(tmp_path, clock, history):
    """Create a RoutineStore backed by a temp directory."""
    return RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=history.delete_conversation)


@pytest.mark.unit
@pytest.mark.parametrize("status", ["pending", "running", "completed", "failed"])
def test_deleting_latest_scheduled_run_preserves_schedule(tmp_path, store, clock, history, status):
    """Deleting today's run must not repeat it while yesterday's history remains."""
    routine = store.create_routine("Daily report", cron="0 9 * * *")
    store.create_tasks(routine.id, [{"description": "Report", "instruction": "Write the daily report", "agent_profile": "code_expert"}])

    clock.move_to(datetime(2026, 7, 1, 9, tzinfo=timezone.utc))
    yesterday = store.queue_run(routine.id)
    store.stamp_last_run_spawned(routine.id)
    result = store.get_task_results(yesterday.id)[0]
    store.mark_task_result_running(result.id)
    store.update_run_status(yesterday.id)
    clock.move_to(datetime(2026, 7, 1, 9, 5, tzinfo=timezone.utc))
    store.mark_task_result_completed(result.id, "Yesterday's report")
    store.update_run_status(yesterday.id)

    clock.move_to(datetime(2026, 7, 2, 9, tzinfo=timezone.utc))
    assert [r.id for r in store.get_due_recurring_routines(datetime.now(timezone.utc))] == [routine.id]
    today = store.queue_run(routine.id)
    store.stamp_last_run_spawned(routine.id)
    result = store.get_task_results(today.id)[0]
    if status == "running":
        store.mark_task_result_running(result.id)
    elif status == "completed":
        store.mark_task_result_completed(result.id, "Today's report")
    elif status == "failed":
        store.mark_task_result_failed(result.id, "Report failed")
    store.update_run_status(today.id)

    clock.move_to(datetime(2026, 7, 2, 9, 10, tzinfo=timezone.utc))
    store.delete_run(today.id)
    reopened = RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=history.delete_conversation)
    assert reopened.get_run(yesterday.id).status == "completed"
    assert reopened.get_due_recurring_routines(datetime.now(timezone.utc)) == []

    clock.move_to(datetime(2026, 7, 3, 9, tzinfo=timezone.utc))
    assert [r.id for r in reopened.get_due_recurring_routines(datetime.now(timezone.utc))] == [routine.id]


@pytest.mark.unit
def test_later_completion_remains_the_schedule_anchor(store, clock):
    """A long run still skips occurrences passed before it finished."""
    routine = store.create_routine("Daily report", cron="0 9 * * *")
    store.create_tasks(routine.id, [{"description": "Report", "instruction": "Write the daily report", "agent_profile": "code_expert"}])
    clock.move_to(datetime(2026, 7, 1, 9, tzinfo=timezone.utc))
    run = store.queue_run(routine.id)
    store.stamp_last_run_spawned(routine.id)
    result = store.get_task_results(run.id)[0]
    store.mark_task_result_running(result.id)
    store.update_run_status(run.id)

    clock.move_to(datetime(2026, 7, 2, 9, 10, tzinfo=timezone.utc))
    assert store.get_due_recurring_routines(datetime.now(timezone.utc)) == []
    store.mark_task_result_completed(result.id, "Report")
    store.update_run_status(run.id)
    assert store.get_due_recurring_routines(datetime.now(timezone.utc)) == []

    clock.move_to(datetime(2026, 7, 3, 9, tzinfo=timezone.utc))
    assert [r.id for r in store.get_due_recurring_routines(datetime.now(timezone.utc))] == [routine.id]


@pytest.mark.unit
def test_cron_runs_in_the_routine_timezone(store, clock):
    routine = store.create_routine("Morning report", cron="0 9 * * *", timezone="America/Chicago")
    clock.move_to(datetime(2026, 7, 1, 13, 59, tzinfo=timezone.utc))
    assert store.get_due_recurring_routines(datetime.now(timezone.utc)) == []
    clock.move_to(datetime(2026, 7, 1, 14, tzinfo=timezone.utc))
    assert [r.id for r in store.get_due_recurring_routines(datetime.now(timezone.utc))] == [routine.id]


@pytest.mark.unit
def test_create_and_get(store):
    """Create a routine and retrieve it."""
    routine = store.create_routine("test routine")
    assert routine.description == "test routine"
    assert routine.status == "active"

    retrieved = store.get_routine(routine.id)
    assert retrieved is not None
    assert retrieved.id == routine.id
    assert retrieved.description == routine.description


@pytest.mark.unit
def test_create_routine_with_timezone(store):
    """Create a routine with a specific timezone."""
    routine = store.create_routine("test routine", cron="0 * * * *", timezone="America/Chicago")
    assert routine.timezone == "America/Chicago"

    retrieved = store.get_routine(routine.id)
    assert retrieved.timezone == "America/Chicago"


@pytest.mark.unit
def test_create_routine_timezone_defaults_to_utc(store):
    """Routine timezone defaults to UTC when not specified."""
    routine = store.create_routine("test routine")
    assert routine.timezone == "UTC"

    retrieved = store.get_routine(routine.id)
    assert retrieved.timezone == "UTC"


@pytest.mark.unit
def test_list_routines(store):
    """List all routines."""
    store.create_routine("routine 1")
    store.create_routine("routine 2")
    routines = store.list_routines()
    assert len(routines) == 2


@pytest.mark.unit
def test_list_routines_with_status_filter(store):
    """List routines filtered by status."""
    g1 = store.create_routine("active routine")
    g2 = store.create_routine("paused routine")
    store.set_routine_status(g2.id, "paused")

    active = store.list_routines(status="active")
    assert len(active) == 1
    assert active[0].id == g1.id

    paused = store.list_routines(status="paused")
    assert len(paused) == 1
    assert paused[0].id == g2.id


@pytest.mark.unit
def test_delete_routine(store):
    """Delete a routine removes it."""
    routine = store.create_routine("to delete")
    store.delete_routine(routine.id)
    assert store.get_routine(routine.id) is None
    assert store.list_routines() == []


@pytest.mark.unit
def test_get_nonexistent_routine(store):
    """Getting a nonexistent routine returns None."""
    assert store.get_routine("nonexistent") is None


@pytest.mark.unit
def test_set_routine_status(store):
    """Pause and resume a routine."""
    routine = store.create_routine("routine")
    store.set_routine_status(routine.id, "paused")
    assert store.get_routine(routine.id).status == "paused"
    store.set_routine_status(routine.id, "active")
    assert store.get_routine(routine.id).status == "active"


@pytest.mark.unit
def test_create_and_list_tasks(store):
    """Create tasks and list them."""
    routine = store.create_routine("routine")
    t1 = store.create_tasks(routine.id, [{"description": "task 1", "instruction": "do first", "agent_profile": "research_agent"}])[0]
    store.create_tasks(routine.id, [{"description": "task 2", "instruction": "do second", "agent_profile": "code_expert", "depends_on": [t1.id]}])
    tasks = store.list_tasks(routine.id)
    assert len(tasks) == 2
    assert tasks[0].id == t1.id
    assert tasks[1].depends_on == [t1.id]


@pytest.mark.unit
def test_create_task_on_missing_routine(store):
    """Creating a task on a nonexistent routine raises ValueError."""
    with pytest.raises(ValueError, match="not found"):
        store.create_tasks("bad-id", [{"description": "task", "instruction": "inst", "agent_profile": "code_expert"}])


@pytest.mark.unit
def test_queue_run(store):
    """Spawning a run creates task results."""
    routine = store.create_routine("routine", cron="0 * * * *")
    store.create_tasks(routine.id, [{"description": "t1", "instruction": "prompt", "agent_profile": "code_expert"}])
    store.create_tasks(routine.id, [{"description": "t2", "instruction": "prompt", "agent_profile": "code_expert"}])

    run = store.queue_run(routine.id)
    assert run.run_number == 1
    assert run.status == "pending"

    results = store.get_task_results(run.id)
    assert len(results) == 2
    assert all(tr.status == "pending" for tr in results)


@pytest.mark.unit
def test_run_number_increments(store):
    """Run numbers increment."""
    routine = store.create_routine("routine", cron="0 * * * *")
    store.create_tasks(routine.id, [{"description": "t1", "instruction": "prompt", "agent_profile": "code_expert"}])
    r1 = store.queue_run(routine.id)
    r2 = store.queue_run(routine.id)
    assert r1.run_number == 1
    assert r2.run_number == 2


@pytest.mark.unit
def test_get_run(store):
    """Get a run by ID."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    found = store.get_run(run.id)
    assert found is not None
    assert found.id == run.id


@pytest.mark.unit
def test_get_run_not_found(store):
    """Get a nonexistent run returns None."""
    assert store.get_run("no-such-run") is None


@pytest.mark.unit
def test_get_routine_runs(store):
    """List runs for a routine."""
    routine = store.create_routine("routine", cron="0 * * * *")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    store.queue_run(routine.id)
    store.queue_run(routine.id)
    runs = store.get_routine_runs(routine.id)
    assert len(runs) == 2
    assert runs[0].run_number < runs[1].run_number


@pytest.mark.unit
def test_update_run_status_completed(store):
    """Run status becomes 'completed' when all tasks complete."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)

    store.mark_task_result_completed(results[0].id, "done")
    status = store.update_run_status(run.id)
    assert status == "completed"


@pytest.mark.unit
def test_update_run_status_failed(store):
    """Run status becomes 'failed' when a task fails with no pending."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)

    store.mark_task_result_failed(results[0].id, "error")
    status = store.update_run_status(run.id)
    assert status == "failed"


@pytest.mark.unit
def test_delete_run(store):
    """Delete a run removes it."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    assert store.delete_run(run.id) is None
    assert store.get_run(run.id) is None


@pytest.mark.unit
def test_delete_run_deletes_execution_history(store, history):
    """Delete run removes its conversation data without exposing storage IDs."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)
    store.set_agent_run(results[0].id, conversation_id="conv-123", agent_run_id="agent-run")
    history.save_conversation_title("conv-123", "Execution history")

    assert store.delete_run(run.id) is None
    assert history.load_conversation_metadata("conv-123") == {}


def _setup(store):
    """Create a routine with one task and one run."""
    routine = store.create_routine("routine")
    task = store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])[0]
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)
    return routine, task, run, results[0]


@pytest.mark.unit
def test_mark_running(store):
    """Mark a task result as running sets started_at."""
    _, _, run, tr = _setup(store)
    store.mark_task_result_running(tr.id)
    updated = store.get_task_results(run.id)[0]
    assert updated.status == "running"
    assert updated.started_at is not None


@pytest.mark.unit
def test_mark_completed(store):
    """Mark completed sets result and completed_at."""
    _, _, run, tr = _setup(store)
    store.mark_task_result_completed(tr.id, "all done")
    updated = store.get_task_results(run.id)[0]
    assert updated.status == "completed"
    assert updated.result == "all done"
    assert updated.completed_at is not None


@pytest.mark.unit
def test_mark_failed(store):
    """Mark failed sets error and completed_at."""
    _, _, run, tr = _setup(store)
    store.mark_task_result_failed(tr.id, "boom")
    updated = store.get_task_results(run.id)[0]
    assert updated.status == "failed"
    assert updated.error == "boom"


@pytest.mark.unit
def test_increment_retry(store):
    """Increment retry bumps count and records error."""
    _, _, run, tr = _setup(store)
    store.increment_retry(tr.id, "err1")
    updated = store.get_task_results(run.id)[0]
    assert updated.retry_count == 1
    assert updated.error == "err1"

    store.increment_retry(tr.id, "err2")
    updated = store.get_task_results(run.id)[0]
    assert updated.retry_count == 2
    assert updated.error == "err2"


@pytest.mark.unit
def test_set_agent_run(store):
    """Set conversation ID on a task result."""
    _, _, run, tr = _setup(store)
    store.set_agent_run(tr.id, conversation_id="conv-abc", agent_run_id="agent-run")
    updated = store.get_task_results(run.id)[0]
    assert updated.conversation_id == "conv-abc"


@pytest.mark.unit
def test_no_deps_ready_immediately(store):
    """Tasks with no deps are ready immediately."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t1", "instruction": "p", "agent_profile": "code_expert"}])
    store.queue_run(routine.id)

    ready = store.get_ready_task_results()
    assert len(ready) == 1
    assert ready[0][1].description == "t1"


@pytest.mark.unit
def test_deps_block_until_met(store):
    """Tasks with deps are not ready until deps complete."""
    routine = store.create_routine("routine")
    t1 = store.create_tasks(routine.id, [{"description": "t1", "instruction": "p1", "agent_profile": "code_expert"}])[0]
    store.create_tasks(routine.id, [{"description": "t2", "instruction": "p2", "agent_profile": "code_expert", "depends_on": [t1.id]}])
    run = store.queue_run(routine.id)

    # Only t1 should be ready
    ready = store.get_ready_task_results()
    assert len(ready) == 1
    assert ready[0][1].description == "t1"

    # Complete t1, now t2 should be ready
    results = store.get_task_results(run.id)
    t1_result = [r for r in results if r.task_id == t1.id][0]
    store.mark_task_result_completed(t1_result.id, "done")

    ready = store.get_ready_task_results()
    assert len(ready) == 1
    assert ready[0][1].description == "t2"


@pytest.mark.unit
def test_paused_routine_manual_run_included(store):
    """A run queued on a paused routine still surfaces — pause only stops the
    cron schedule, not execution of a manually-triggered (or in-flight) run."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t1", "instruction": "p", "agent_profile": "code_expert"}])
    store.queue_run(routine.id)
    store.set_routine_status(routine.id, "paused")

    ready = store.get_ready_task_results()
    assert len(ready) == 1
    assert ready[0][1].description == "t1"


@pytest.mark.unit
def test_completed_run_excluded(store):
    """Completed runs don't contribute ready results."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t1", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)
    store.mark_task_result_completed(results[0].id, "done")
    store.update_run_status(run.id)

    ready = store.get_ready_task_results()
    assert len(ready) == 0


@pytest.mark.unit
def test_failed_dep_cascades_to_downstream(store):
    """update_run_status cascades failures to pending tasks with failed deps."""
    routine = store.create_routine("routine")
    t1 = store.create_tasks(routine.id, [{"description": "t1", "instruction": "p", "agent_profile": "code_expert"}])[0]
    t2 = store.create_tasks(routine.id, [{"description": "t2", "instruction": "p", "agent_profile": "code_expert", "depends_on": [t1.id]}])[0]
    run = store.queue_run(routine.id)
    results = {tr.task_id: tr for tr in store.get_task_results(run.id)}

    store.mark_task_result_failed(results[t1.id].id, "boom")
    store.update_run_status(run.id)

    updated = {tr.task_id: tr for tr in store.get_task_results(run.id)}
    assert updated[t2.id].status == "failed"
    run_after = store.get_run(run.id)
    assert run_after.status == "failed"


@pytest.mark.unit
def test_returns_completed_deps(store):
    """Returns descriptions and results for completed deps."""
    routine = store.create_routine("routine")
    t1 = store.create_tasks(routine.id, [{"description": "Step 1", "instruction": "do step 1", "agent_profile": "code_expert"}])[0]
    store.create_tasks(routine.id, [{"description": "Step 2", "instruction": "do step 2", "agent_profile": "code_expert", "depends_on": [t1.id]}])
    run = store.queue_run(routine.id)

    results = store.get_task_results(run.id)
    t1_result = [r for r in results if r.task_id == t1.id][0]
    store.mark_task_result_completed(t1_result.id, "step 1 output")

    completed = store.get_completed_results_for_tasks(run.id, [t1.id])
    assert len(completed) == 1
    assert completed[0] == ("Step 1", "step 1 output")


@pytest.mark.unit
def test_reset_stale_running(store):
    """Running task results are reset to pending."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t1", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)

    store.mark_task_result_running(results[0].id)
    store.update_run_status(run.id)

    # Simulate restart
    store.reset_stale_running()

    updated = store.get_task_results(run.id)
    assert updated[0].status == "pending"
    assert updated[0].started_at is None

    run_after = store.get_run(run.id)
    assert run_after.status == "pending"


@pytest.mark.unit
def test_reset_stale_running_cascades_failures(store):
    """Pending tasks blocked by a failed dep are cascaded to failed on reset."""
    routine = store.create_routine("routine", cron="* * * * *")
    t1 = store.create_tasks(routine.id, [{"description": "t1", "instruction": "p", "agent_profile": "code_expert"}])[0]
    t2 = store.create_tasks(routine.id, [{"description": "t2", "instruction": "p", "agent_profile": "code_expert", "depends_on": [t1.id]}])[0]
    run = store.queue_run(routine.id)
    results = {tr.task_id: tr for tr in store.get_task_results(run.id)}

    # Exhaust t1 retries so it stays failed
    store.mark_task_result_failed(results[t1.id].id, "error")

    # Simulate restart — cascade should fail t2 and close the run
    store.reset_stale_running()

    updated = {tr.task_id: tr for tr in store.get_task_results(run.id)}
    assert updated[t2.id].status == "failed"
    assert "dependency" in (updated[t2.id].error or "").lower()

    run_after = store.get_run(run.id)
    assert run_after.status == "failed"


@pytest.mark.unit
def test_delete_routine_cascades(store, history):
    """Deleting a routine removes its runs and associated conversation data."""
    routine = store.create_routine("routine")
    store.create_tasks(routine.id, [{"description": "t", "instruction": "p", "agent_profile": "code_expert"}])
    run = store.queue_run(routine.id)
    results = store.get_task_results(run.id)
    store.set_agent_run(results[0].id, conversation_id="conv-xyz", agent_run_id="agent-run")
    history.save_conversation_title("conv-xyz", "Execution history")

    assert store.delete_routine(routine.id) is None
    assert history.load_conversation_metadata("conv-xyz") == {}
    assert store.get_routine(routine.id) is None


def _finish(store, run_id, status="completed"):
    result = store.get_task_results(run_id)[0]
    if status == "completed":
        store.mark_task_result_completed(result.id, "done")
    else:
        store.mark_task_result_failed(result.id, "broken")
    store.update_run_status(run_id)


@pytest.mark.unit
@pytest.mark.parametrize("status", ["completed", "failed"])
def test_finished_run_is_read_from_disk_once(tmp_path, store, status):
    """Listing runs again does not open the file of a run that has finished."""
    routine = store.create_routine("Report")
    store.create_tasks(routine.id, [{"description": "T", "instruction": "I"}])
    run = store.queue_run(routine.id)
    _finish(store, run.id, status)
    before = store.get_routine_runs(routine.id)

    (tmp_path / "routines" / routine.id / "runs" / f"{run.id}.json").write_text("not json", encoding="utf-8")

    assert before[0].status == status
    assert store.get_routine_runs(routine.id) == before
    assert store.get_ready_task_results() == []


@pytest.mark.unit
def test_listed_runs_follow_later_changes(store):
    """Listing runs shows a run finishing, a new run and a deleted run."""
    routine = store.create_routine("Report")
    store.create_tasks(routine.id, [{"description": "T", "instruction": "I"}])
    first = store.queue_run(routine.id)
    assert [r.status for r in store.get_routine_runs(routine.id)] == ["pending"]

    _finish(store, first.id)
    assert [r.status for r in store.get_routine_runs(routine.id)] == ["completed"]

    second = store.queue_run(routine.id)
    assert [(r.id, r.status) for r in store.get_routine_runs(routine.id)] == [
        (first.id, "completed"), (second.id, "pending"),
    ]

    store.delete_run(first.id)
    assert [r.id for r in store.get_routine_runs(routine.id)] == [second.id]
