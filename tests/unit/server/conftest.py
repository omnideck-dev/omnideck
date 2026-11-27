"""Build the real server app with fakes for the services it reaches outside the process."""

from __future__ import annotations

from pathlib import Path

import pytest

from settings import load_config
from integrations import IntegrationConnectionCache
from server import create_app

from tests.unit.server.support import HEADERS, FakeIntegrationService, supervisor_not_running


@pytest.fixture
def start_server(aiohttp_client):
    """Start ``create_app`` with test doubles; unnamed outside services stay unreachable."""

    async def start(**dependencies):
        dependencies.setdefault("integration_cache", IntegrationConnectionCache(FakeIntegrationService()))
        dependencies.setdefault("supervisor", supervisor_not_running)
        return await aiohttp_client(create_app(**dependencies), headers=HEADERS)

    return start


@pytest.fixture
def vc_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the container home folder at a temp folder."""
    home = tmp_path / "vc"
    home.mkdir()
    monkeypatch.setattr(load_config().virtual_computer, "home_dir", str(home))
    return home.resolve()
