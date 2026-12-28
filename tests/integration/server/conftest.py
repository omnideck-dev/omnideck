"""Build the real server app with fakes for the services it reaches outside the process."""

from pathlib import Path

import pytest

from tests.catalog_entries import STANDARD_INTEGRATIONS
from providers import ConnectedProviders
from server import build_app
from settings import SettingsFile

from tests.unit.server.support import (
    HEADERS, FakeIntegrationService, app_config, supervisor_not_running,
)


@pytest.fixture
def start_server(aiohttp_client, tmp_path: Path):
    """Start the app with test doubles and every store on the test's temp folder."""

    async def start(config=None, **dependencies):
        dependencies.setdefault("ollama_host", None)
        dependencies.setdefault("routine_notifier", None)
        dependencies.setdefault("integrations", FakeIntegrationService())
        dependencies.setdefault("integration_catalog", dict(STANDARD_INTEGRATIONS))
        dependencies.setdefault("external_url", None)
        dependencies.setdefault("supervisor", supervisor_not_running)
        dependencies.setdefault("providers", ConnectedProviders(SettingsFile(tmp_path), sockets_dir=tmp_path / "sockets"))
        app = build_app(config or app_config(tmp_path, tmp_path / "vc"), **dependencies)
        return await aiohttp_client(app, headers=HEADERS)

    return start
