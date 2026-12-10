"""Integration discovery gates background work at startup without blocking recovery."""

import asyncio

import pytest
from integrations import IntegrationError

from tests.fast_discovery_polls import fast_discovery_polls
from tests.unit.server.support import FakeIntegrationService

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

WORK_GMAIL = {
    "id": "work", "slug": "gmail", "state": "running", "label": "Work mail",
    "operation_grants": ["email.messages.search"],
}


class CountingService(FakeIntegrationService):
    def __init__(self, connections: list[dict] | None = None) -> None:
        super().__init__(connections)
        self.calls = 0
        self.error: Exception | None = None

    async def list_connections(self) -> list[dict]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return await super().list_connections()


@pytest.fixture(autouse=True)
def setup_is_complete(settings):
    settings.save({"setup_complete": True})


async def _background_work_running(client) -> bool:
    return (await (await client.get("/api/runner/status")).json())["running"]


async def _wait_until_running(client) -> None:
    async with asyncio.timeout(2):
        while not await _background_work_running(client):
            await asyncio.sleep(0.01)


async def _category_ids(client) -> set[str]:
    return {category["id"] for category in await (await client.get("/api/tool-categories")).json()}


async def _wait_for_calls(service: CountingService, count: int) -> None:
    async with asyncio.timeout(2):
        while service.calls < count:
            await asyncio.sleep(0.01)


async def test_successful_empty_snapshot_starts_background_work_and_cleanup_stops_polling(start_server):
    service = CountingService()
    with fast_discovery_polls():
        client = await start_server(integrations=service)
        await _wait_until_running(client)
        assert not any(category.startswith("integration:") for category in await _category_ids(client))
        await client.close()
        calls = service.calls
        await asyncio.sleep(0.05)
    assert service.calls == calls


async def test_discovery_keeps_retrying_and_background_work_starts_once_it_recovers(start_server):
    service = CountingService([WORK_GMAIL])
    service.error = IntegrationError("not ready")
    with fast_discovery_polls():
        client = await start_server(integrations=service)
        await _wait_for_calls(service, 3)
        assert not await _background_work_running(client)
        assert "integration:work" not in await _category_ids(client)
        service.error = None
        await _wait_until_running(client)
        assert "integration:work" in await _category_ids(client)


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

    client = await start_server(integrations=HangingService())
    await asyncio.wait_for(entered.wait(), 1)
    assert not await _background_work_running(client)
    await asyncio.wait_for(client.close(), 2)
    assert cancelled.is_set()
