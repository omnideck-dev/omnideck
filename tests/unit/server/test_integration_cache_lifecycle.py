"""Integration discovery gates background work at startup without blocking recovery."""

import asyncio

import pytest

from integrations import IntegrationConnectionCache
from settings import save_settings

from tests.unit.server.support import FakeIntegrationService

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


class RecordingScheduler:
    """Reports when the app starts background work."""

    def __init__(self) -> None:
        self.running = False
        self.started = asyncio.Event()

    def register(self, _source) -> None:
        pass

    def wake(self) -> None:
        pass

    async def start(self) -> None:
        self.running = True
        self.started.set()

    async def stop(self) -> None:
        self.running = False


class FlakyService(FakeIntegrationService):
    def __init__(self) -> None:
        super().__init__()
        self.error: Exception | None = OSError("not ready")

    async def list_connections(self) -> list[dict]:
        if self.error is not None:
            raise self.error
        return []


@pytest.fixture(autouse=True)
def setup_is_complete():
    save_settings({"setup_complete": True})


async def test_successful_empty_snapshot_starts_background_work_and_cleanup_stops_polling(start_server):
    cache = IntegrationConnectionCache(FakeIntegrationService(), poll_interval=60)
    scheduler = RecordingScheduler()
    client = await start_server(integration_cache=cache, scheduler=scheduler)
    await asyncio.wait_for(scheduler.started.wait(), 2)
    assert cache.available and cache.snapshot() == ()
    await client.close()
    assert not cache.available
    assert not scheduler.running


async def test_discovery_keeps_retrying_and_background_work_starts_once_it_recovers(start_server):
    service = FlakyService()
    cache = IntegrationConnectionCache(service, poll_interval=.01)
    scheduler = RecordingScheduler()
    await start_server(integration_cache=cache, scheduler=scheduler)
    await asyncio.sleep(.05)
    assert not cache.available
    assert not scheduler.started.is_set()
    service.error = None
    await asyncio.wait_for(scheduler.started.wait(), 2)
    assert cache.available


async def test_shutdown_cancels_a_pending_discovery_request(start_server):
    entered, cancelled = asyncio.Event(), asyncio.Event()

    class HangingService(FakeIntegrationService):
        async def list_connections(self) -> list[dict]:
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
            return []

    scheduler = RecordingScheduler()
    client = await start_server(integration_cache=IntegrationConnectionCache(HangingService()), scheduler=scheduler)
    await asyncio.wait_for(entered.wait(), 1)
    await asyncio.wait_for(client.close(), 2)
    assert cancelled.is_set()
    assert not scheduler.started.is_set()
