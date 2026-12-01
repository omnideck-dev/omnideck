"""Routine routes that reach the shared scheduler."""

from datetime import datetime, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web

from server._scheduling import SCHEDULER_KEY
from server._task_routes import register_task_routes
from tasks._file_store import FileTaskStore

HEADERS = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture
async def routes(tmp_path, monkeypatch, aiohttp_client):
    store = FileTaskStore(tmp_path / "routines")
    monkeypatch.setattr("server._task_routes.get_store", lambda: store)
    scheduler = MagicMock()
    scheduler.running = True
    source = MagicMock()
    source.enabled = True
    source.status = {"paused": False, "active_tasks": 1, "max_concurrent": 4, "running_routine_ids": ["r"]}
    app = web.Application()
    app[SCHEDULER_KEY] = scheduler
    app["routine_work_source"] = source
    register_task_routes(app)
    client = await aiohttp_client(app, headers=HEADERS)
    return client, store, scheduler, source


async def test_run_now_wakes_the_scheduler(routes):
    client, store, scheduler, _source = routes
    routine = store.create_routine("Morning digest", auto_run=False)
    response = await client.post(f"/api/routines/{routine.id}/trigger")
    assert response.status == 201
    scheduler.wake.assert_called_once_with()


@pytest.mark.parametrize("scheduler_running,source_enabled,expected", [
    (True, True, True), (False, True, False), (True, False, False),
])
async def test_runner_status_is_running_only_when_scheduler_and_source_are(
    routes, scheduler_running, source_enabled, expected,
):
    client, _store, scheduler, source = routes
    scheduler.running = scheduler_running
    source.enabled = source_enabled
    body = await (await client.get("/api/runner/status")).json()
    assert body["running"] is expected
    assert body["max_concurrent"] == 4 and body["active_tasks"] == 1


async def test_listed_routines_carry_the_next_scheduled_run(routes):
    client, store, _scheduler, _source = routes
    store.create_routine("New year greeting", cron="0 0 1 1 *", timezone="UTC")
    store.create_routine("One-off", auto_run=False)

    body = await (await client.get("/api/routines")).json()
    by_description = {r["description"]: r for r in body["routines"]}

    next_run = datetime.fromisoformat(by_description["New year greeting"]["next_run_at"])
    assert next_run.tzinfo is not None
    assert (next_run.month, next_run.day, next_run.hour, next_run.minute) == (1, 1, 0, 0)
    assert next_run > datetime.now(timezone.utc)
    assert by_description["One-off"]["next_run_at"] is None


async def test_routine_detail_carries_the_next_scheduled_run_in_its_timezone(routes):
    client, store, _scheduler, _source = routes
    routine = store.create_routine("Morning digest", cron="0 9 * * *", timezone="America/Chicago")

    body = await (await client.get(f"/api/routines/{routine.id}")).json()

    next_run = datetime.fromisoformat(body["routine"]["next_run_at"])
    assert next_run.astimezone(ZoneInfo("America/Chicago")).hour == 9


async def test_paused_and_invalid_schedules_have_no_next_run(routes):
    client, store, _scheduler, _source = routes
    paused = store.create_routine("Paused digest", cron="0 9 * * *")
    store.set_routine_status(paused.id, "paused")
    broken = store.create_routine("Broken schedule", cron="not a cron")

    paused_body = await (await client.get(f"/api/routines/{paused.id}")).json()
    broken_body = await (await client.get(f"/api/routines/{broken.id}")).json()

    assert paused_body["routine"]["next_run_at"] is None
    assert broken_body["routine"]["next_run_at"] is None


async def test_a_schedule_that_can_never_fire_does_not_break_the_routine_list(routes):
    client, store, _scheduler, _source = routes
    store.create_routine("Morning digest", cron="0 9 * * *")
    store.create_routine("February 31st", cron="0 0 31 2 *")

    response = await client.get("/api/routines")

    assert response.status == 200
    by_description = {r["description"]: r for r in (await response.json())["routines"]}
    assert by_description["Morning digest"]["next_run_at"] is not None
    assert by_description["February 31st"]["next_run_at"] is None


async def test_resume_replies_with_the_next_scheduled_run(routes):
    client, store, _scheduler, _source = routes
    routine = store.create_routine("New year greeting", cron="0 0 1 1 *", timezone="UTC")
    store.set_routine_status(routine.id, "paused")

    body = await (await client.post(f"/api/routines/{routine.id}/resume")).json()

    assert body["status"] == "active"
    next_run = datetime.fromisoformat(body["next_run_at"])
    assert (next_run.month, next_run.day) == (1, 1)
    assert next_run > datetime.now(timezone.utc)


@pytest.mark.parametrize("cron", [None, "not a cron"])
async def test_resume_without_a_usable_schedule_replies_with_no_next_run(routes, cron):
    client, store, _scheduler, _source = routes
    routine = store.create_routine("Unscheduled", cron=cron, auto_run=False)
    store.set_routine_status(routine.id, "paused")

    response = await client.post(f"/api/routines/{routine.id}/resume")

    assert response.status == 200
    assert (await response.json())["next_run_at"] is None
