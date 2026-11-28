"""Real HTTP routes, supervisor, vault, and broker processes on local transports."""

from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from agents import AgentProfileStore
from artifacts import ArtifactStore
from brokering import call_supervisor
from conversations import ConversationFiles
from routines import FileRoutineStore
from skills import SkillStore
from supervisor import Supervisor
from settings import SettingsFile, load_config
from integrations import IntegrationConnectionCache, IntegrationService
from providers import VisionModel
from server import create_app

from tests.unit.server.support import HEADERS, StubProviders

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
        integrations = IntegrationService(supervisor.app_sock_path)
        cache = IntegrationConnectionCache(integrations, poll_interval=.05)
        home = root / "home"
        conversation_files = ConversationFiles(home / "conversations")
        profiles = AgentProfileStore(home / "agent_profiles")
        skills = SkillStore(home / "skills")
        routine_store = FileRoutineStore(home / "routines", delete_history=conversation_files.delete_conversation)
        settings = SettingsFile(home)
        providers = StubProviders()
        app = create_app(
            integration_cache=cache,
            settings=settings,
            profiles=profiles,
            skills=skills,
            conversation_files=conversation_files,
            artifacts=ArtifactStore(home / "artifacts", Path(config.virtual_computer.home_dir)),
            routine_store=routine_store,
            providers=providers,
            integrations=integrations,
            supervisor=ask_supervisor,
            integration_catalog=public_catalog,
            external_url=None,
            config=config,
            ollama_host=None,
            routine_notifier=None,
            **app_args,
        )
        try:
            async with TestClient(TestServer(app), headers=HEADERS) as client:
                yield SimpleNamespace(
                    client=client, supervisor=supervisor, config=config, cache=cache, integrations=integrations,
                    profiles=profiles, skills=skills, routine_store=routine_store,
                    providers=providers, vision=VisionModel(settings, providers.get),
                )
        finally:
            await supervisor.stop()
            load_config.cache_clear()

    return start
