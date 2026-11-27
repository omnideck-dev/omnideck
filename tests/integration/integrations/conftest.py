"""Real HTTP routes, supervisor, vault, and broker processes on local transports."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from brokering import call_supervisor
from supervisor import Supervisor
from settings import load_config
from integrations import IntegrationConnectionCache, integration_service
from server import create_app

from tests.unit.server.support import HEADERS

from .fixtures._host_paths import make_host_paths


@pytest.fixture
def integration_app(tmp_path_factory, monkeypatch):
    @asynccontextmanager
    async def start(catalog, *, google_endpoints=None):
        # Short paths keep Unix socket names below the platform's length limit.
        root = tmp_path_factory.mktemp("integrations")
        # Deletion cleans saved assignments; keep app state inside this fixture.
        monkeypatch.setenv("OMNIDECK_HOME_DIR", str(root / "home"))
        load_config.cache_clear()
        config = load_config()
        monkeypatch.setattr(config.integrations, "app_sock_path", str(root / "app.sock"))
        monkeypatch.setattr(config.integrations, "sockets_dir", str(root / "s"))
        public_catalog = {key: entry for key, entry in catalog.items() if entry.kind == "integration"}
        supervisor_args = {}
        app_args = {}
        if google_endpoints is not None:
            auth_uri, token_uri = google_endpoints
            supervisor_args["google_token_endpoints"] = frozenset({token_uri})
            app_args.update(google_auth_uri=auth_uri, google_token_uri=token_uri)
        supervisor = Supervisor(
            vault_dir=root / "vault",
            app_sock_path=root / "app.sock",
            sockets_dir=root / "s",
            host_paths=make_host_paths(root),
            catalog=catalog,
            **supervisor_args,
        )

        async def ask_supervisor(verb, args):
            return await call_supervisor(verb, args, app_sock_path=supervisor.app_sock_path)

        await supervisor.start()
        cache = IntegrationConnectionCache(integration_service, poll_interval=.05)
        app = create_app(
            integration_cache=cache,
            supervisor=ask_supervisor,
            integration_catalog=lambda: public_catalog,
            **app_args,
        )
        try:
            async with TestClient(TestServer(app), headers=HEADERS) as client:
                yield SimpleNamespace(client=client, supervisor=supervisor, config=config, cache=cache)
        finally:
            await supervisor.stop()
            load_config.cache_clear()

    return start
