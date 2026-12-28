"""Real HTTP routes, supervisor, vault, and broker processes on local transports."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from agents import AgentProfileStore
from integrations import call_supervisor
from conversations import ConversationFiles
from providers import ConnectedProviders
from routines import RoutineStore
from skills import SkillStore
from settings import SettingsFile
from integrations import ConnectionSnapshot, IntegrationConnectionCache, IntegrationService
from utility_models import VisionModel
from server import build_app

from tests.local_supervisor import LocalSupervisor
from tests.unit.server.support import HEADERS, app_config


async def discover(integrations: IntegrationService) -> ConnectionSnapshot:
    """Take one discovery snapshot, as a new agent run would."""
    cache = IntegrationConnectionCache(integrations)
    cache.start()
    try:
        await cache.wait_loaded()
        return cache.snapshot()
    finally:
        await cache.close()


@pytest.fixture
def integration_app(tmp_path_factory):
    @asynccontextmanager
    async def start(catalog):
        # Short paths keep Unix socket names below the platform's length limit.
        root = tmp_path_factory.mktemp("integrations")
        home = root / "home"
        config = app_config(home, root / "vc")
        public_catalog = {key: entry for key, entry in catalog.items() if entry.kind == "integration"}
        supervisor = LocalSupervisor(root, catalog)

        async def ask_supervisor(verb, args):
            return await call_supervisor(verb, args, app_sock_path=supervisor.app_sock_path)

        await supervisor.start()
        integrations = IntegrationService(supervisor.app_sock_path)
        providers = ConnectedProviders(SettingsFile(home), sockets_dir=supervisor.sockets_dir)
        app = build_app(
            config,
            providers=providers,
            integrations=integrations,
            supervisor=ask_supervisor,
            integration_catalog=public_catalog,
            external_url=None,
            ollama_host=None,
            routine_notifier=None,
        )
        conversation_files = ConversationFiles(home / "conversations")
        try:
            async with TestClient(TestServer(app), headers=HEADERS) as client:

                async def categories() -> dict[str, dict]:
                    response = await client.get("/api/tool-categories")
                    assert response.status == 200
                    return {category["id"]: category for category in await response.json()}

                yield SimpleNamespace(
                    client=client, supervisor=supervisor, config=config, integrations=integrations,
                    profiles=AgentProfileStore(home / "agent_profiles"), skills=SkillStore(home / "skills"),
                    routine_store=RoutineStore(home / "routines", default_timezone="UTC", delete_history=conversation_files.delete_conversation),
                    providers=providers, vision=VisionModel(SettingsFile(home), providers.get_client),
                    discover=lambda: discover(integrations), categories=categories,
                )
        finally:
            await supervisor.stop()

    return start
