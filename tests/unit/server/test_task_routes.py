"""Routine routes that reach the shared scheduler."""

import asyncio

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
