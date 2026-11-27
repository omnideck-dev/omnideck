"""GET /api/tool-categories serializes the gated catalog.

Each category carries its id, label, description, the tool names it grants,
and per-integration connection state (null for a static category).
"""

import pytest

from integrations import IntegrationConnectionCache

from tests.unit.server.support import FakeIntegrationService

pytestmark = pytest.mark.unit

WORK_GMAIL = {
    "id": "work", "slug": "gmail", "state": "running", "label": "Work mail",
    "operation_grants": ["email.messages.search"],
}


class CountingService(FakeIntegrationService):
    def __init__(self, connections) -> None:
        super().__init__(connections)
        self.calls = 0

    async def list_connections(self) -> list[dict]:
        self.calls += 1
        return await super().list_connections()


@pytest.fixture
async def catalog(start_server):
    service = CountingService([WORK_GMAIL])
    cache = IntegrationConnectionCache(service, poll_interval=60)
    client = await start_server(integration_cache=cache)
    await cache.wait_loaded()
    response = await client.get("/api/tool-categories")
    assert response.status == 200
    return {category["id"]: category for category in await response.json()}, service


async def test_static_category_lists_its_tools_and_has_no_connection_state(catalog):
    categories, _service = catalog
    static = next(category for category in categories.values() if category["connection_id"] is None)
    assert static["label"] and static["description"]
    assert static["tool_count"] == len(static["tools"]) > 0
    assert static["connected"] is None


async def test_restricted_browser_category_is_not_listed(catalog):
    categories, _service = catalog
    assert "browser" not in categories


async def test_connected_integration_grants_only_its_granted_operations(catalog):
    categories, service = catalog
    email = categories["integration:work"]
    assert email["connection_id"] == "work"
    assert email["connected"] is True
    assert len(email["tools"]) == 1
    assert email["tools"][0].startswith("search_email_")
    assert email["operations"][0]["id"] == "email.messages.search"
    assert service.calls == 1
