"""Routine routes that reach the shared scheduler."""

import pytest

from routines import FileTaskStore

pytestmark = pytest.mark.unit


class FakeScheduler:
    """Counts wakes; the test decides whether it is running."""

    def __init__(self) -> None:
        self.running = True
        self.wakes = 0
        self.sources = []

    def register(self, source) -> None:
        self.sources.append(source)

    def wake(self) -> None:
        self.wakes += 1

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass


@pytest.fixture
async def routes(tmp_path, start_server):
    store = FileTaskStore(tmp_path / "routines")
    scheduler = FakeScheduler()
    client = await start_server(scheduler=scheduler, routine_store=store)
    return client, store, scheduler


async def test_run_now_wakes_the_scheduler(routes):
    client, store, scheduler = routes
    routine = store.create_routine("Morning digest", auto_run=False)
    wakes = scheduler.wakes
    response = await client.post(f"/api/routines/{routine.id}/trigger")
    assert response.status == 201
    assert scheduler.wakes == wakes + 1
    assert [run.id for run in store.get_routine_runs(routine.id)] == [(await response.json())["run_id"]]


async def test_routes_read_the_app_routine_store(routes):
    client, store, _scheduler = routes
    routine = store.create_routine("Morning digest", auto_run=False)
    body = await (await client.get("/api/routines")).json()
    assert [item["id"] for item in body["routines"]] == [routine.id]


@pytest.mark.parametrize("scheduler_running,paused,expected", [
    (True, False, True), (False, False, False), (True, True, False),
])
async def test_runner_status_is_running_only_when_scheduler_runs_and_routines_are_not_paused(
    routes, scheduler_running, paused, expected,
):
    client, _store, scheduler = routes
    scheduler.running = scheduler_running
    if paused:
        assert (await client.post("/api/runner/pause")).status == 200
    body = await (await client.get("/api/runner/status")).json()
    assert body["running"] is expected
    assert body["paused"] is paused
    assert body["max_concurrent"] == 4 and body["active_tasks"] == 0
