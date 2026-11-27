"""Build the real server app with fakes for the services it reaches outside the process."""

import pytest

from settings import load_config
from integrations import IntegrationConnectionCache
from server import create_app

from tests.unit.server.support import HEADERS, FakeIntegrationService, supervisor_not_running


@pytest.fixture(autouse=True)
def home_dir(tmp_path, monkeypatch):
    """Keep the app's state in a temp folder."""
    monkeypatch.setenv("OMNIDECK_HOME_DIR", str(tmp_path))
    load_config.cache_clear()
    yield tmp_path
    load_config.cache_clear()


@pytest.fixture
def start_server(aiohttp_client):
    """Start ``create_app`` with test doubles; unnamed outside services stay unreachable."""

    async def start(**dependencies):
        dependencies.setdefault("integration_cache", IntegrationConnectionCache(FakeIntegrationService()))
        dependencies.setdefault("supervisor", supervisor_not_running)
        return await aiohttp_client(create_app(**dependencies), headers=HEADERS)

    return start
