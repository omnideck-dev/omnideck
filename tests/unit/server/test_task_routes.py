"""Routine routes that reach the shared scheduler."""

import asyncio
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from tests.unit.server.support import app_config

pytestmark = pytest.mark.unit


@pytest.fixture
def config(tmp_path, vc_dir):
    return app_config(tmp_path, vc_dir, scheduling={"poll_interval": 60, "shutdown_timeout": 0})


async def _runner_status(client) -> dict:
    return await (await client.get("/api/runner/status")).json()


async def _wait_until_running(client) -> None:
    async with asyncio.timeout(2):
        while not (await _runner_status(client))["running"]:
            await asyncio.sleep(0.01)


async def _started_run(client, routine_id: str) -> dict:
    async with asyncio.timeout(2):
        while True:
            runs = (await (await client.get(f"/api/routines/{routine_id}/runs")).json())["runs"]
            if runs and runs[0]["started_at"] is not None:
                return runs[0]
            await asyncio.sleep(0.01)


async def test_run_now_wakes_the_scheduler(start_server, settings, routine_store):
    """A manual trigger starts the run long before the next minute-long poll."""
    settings.save({"setup_complete": True})
    client = await start_server()
    await _wait_until_running(client)
    routine = routine_store.create_routine("Morning digest")
    routine_store.create_tasks(routine.id, [{"description": "Digest", "instruction": "Summarize the news"}])
    response = await client.post(f"/api/routines/{routine.id}/trigger")
    assert response.status == 201
    run = await _started_run(client, routine.id)
    assert run["id"] == (await response.json())["run_id"]
    assert [run.id for run in routine_store.get_routine_runs(routine.id)] == [run["id"]]


async def test_routes_read_the_app_routine_store(start_server, routine_store):
    client = await start_server()
    routine = routine_store.create_routine("Morning digest")
    body = await (await client.get("/api/routines")).json()
    assert [item["id"] for item in body["routines"]] == [routine.id]


@pytest.mark.parametrize("setup_complete,paused,expected", [
    (True, False, True), (False, False, False), (True, True, False),
])
async def test_runner_status_is_running_only_when_scheduler_runs_and_routines_are_not_paused(
    start_server, settings, setup_complete, paused, expected,
):
    """The scheduler starts only after setup completes."""
    settings.save({"setup_complete": setup_complete})
    client = await start_server()
    if setup_complete:
        await _wait_until_running(client)
    if paused:
        assert (await client.post("/api/runner/pause")).status == 200
    body = await _runner_status(client)
    assert body["running"] is expected
    assert body["paused"] is paused
    assert body["max_concurrent"] == 4 and body["active_tasks"] == 0


async def test_listed_routines_carry_the_next_scheduled_run(start_server, routine_store):
    client = await start_server()
    routine_store.create_routine("New year greeting", cron="0 0 1 1 *", timezone="UTC")
    routine_store.create_routine("One-off")

    body = await (await client.get("/api/routines")).json()
    by_description = {r["description"]: r for r in body["routines"]}

    next_run = datetime.fromisoformat(by_description["New year greeting"]["next_run_at"])
    assert next_run.tzinfo is not None
    assert (next_run.month, next_run.day, next_run.hour, next_run.minute) == (1, 1, 0, 0)
    assert next_run > datetime.now(UTC)
    assert by_description["One-off"]["next_run_at"] is None


async def test_routine_detail_carries_the_next_scheduled_run_in_its_timezone(start_server, routine_store):
    client = await start_server()
    routine = routine_store.create_routine("Morning digest", cron="0 9 * * *", timezone="America/Chicago")

    body = await (await client.get(f"/api/routines/{routine.id}")).json()

    next_run = datetime.fromisoformat(body["routine"]["next_run_at"])
    assert next_run.astimezone(ZoneInfo("America/Chicago")).hour == 9


async def test_paused_and_invalid_schedules_have_no_next_run(start_server, routine_store):
    client = await start_server()
    paused = routine_store.create_routine("Paused digest", cron="0 9 * * *")
    routine_store.set_routine_status(paused.id, "paused")
    broken = routine_store.create_routine("Broken schedule", cron="not a cron")

    paused_body = await (await client.get(f"/api/routines/{paused.id}")).json()
    broken_body = await (await client.get(f"/api/routines/{broken.id}")).json()

    assert paused_body["routine"]["next_run_at"] is None
    assert broken_body["routine"]["next_run_at"] is None


async def test_a_schedule_that_can_never_fire_does_not_break_the_routine_list(start_server, routine_store):
    client = await start_server()
    routine_store.create_routine("Morning digest", cron="0 9 * * *")
    routine_store.create_routine("February 31st", cron="0 0 31 2 *")

    response = await client.get("/api/routines")

    assert response.status == 200
    by_description = {r["description"]: r for r in (await response.json())["routines"]}
    assert by_description["Morning digest"]["next_run_at"] is not None
    assert by_description["February 31st"]["next_run_at"] is None


async def test_resume_replies_with_the_next_scheduled_run(start_server, routine_store):
    client = await start_server()
    routine = routine_store.create_routine("New year greeting", cron="0 0 1 1 *", timezone="UTC")
    routine_store.set_routine_status(routine.id, "paused")

    body = await (await client.post(f"/api/routines/{routine.id}/resume")).json()

    assert body["status"] == "active"
    next_run = datetime.fromisoformat(body["next_run_at"])
    assert (next_run.month, next_run.day) == (1, 1)
    assert next_run > datetime.now(UTC)


@pytest.mark.parametrize("cron", [None, "not a cron"])
async def test_resume_without_a_usable_schedule_replies_with_no_next_run(start_server, routine_store, cron):
    client = await start_server()
    routine = routine_store.create_routine("Unscheduled", cron=cron)
    routine_store.set_routine_status(routine.id, "paused")

    response = await client.post(f"/api/routines/{routine.id}/resume")

    assert response.status == 200
    assert (await response.json())["next_run_at"] is None
