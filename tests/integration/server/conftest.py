"""Build the real server app with fakes for the services it reaches outside the process."""

from pathlib import Path

import pytest

from agents import AgentProfileStore
from brokering import STANDARD_INTEGRATIONS
from artifacts import ArtifactStore
from conversations import ConversationFiles
from routines import FileRoutineStore
from settings import SettingsFile, load_config
from integrations import IntegrationConnectionCache
from server import create_app
from skills import SkillStore

from tests.unit.server.support import HEADERS, FakeIntegrationService, StubProviders, supervisor_not_running


@pytest.fixture(autouse=True)
def home_dir(tmp_path, monkeypatch):
    """Keep the app's configured state in a temp folder."""
    monkeypatch.setenv("OMNIDECK_HOME_DIR", str(tmp_path))
    load_config.cache_clear()
    yield tmp_path
    load_config.cache_clear()


@pytest.fixture
def start_server(aiohttp_client, tmp_path: Path):
    """Start ``create_app`` with test doubles and every store on the test's temp folder."""

    async def start(**dependencies):
        conversation_files = ConversationFiles(tmp_path / "conversations")
        dependencies.setdefault("integrations", FakeIntegrationService())
        dependencies.setdefault("integration_cache", IntegrationConnectionCache(dependencies["integrations"]))
        dependencies.setdefault("integration_catalog", {entry.slug: entry for entry in STANDARD_INTEGRATIONS})
        dependencies.setdefault("external_url", None)
        dependencies.setdefault("supervisor", supervisor_not_running)
        dependencies.setdefault("providers", StubProviders())
        dependencies.setdefault("settings", SettingsFile(tmp_path))
        dependencies.setdefault("profiles", AgentProfileStore(tmp_path / "agent_profiles"))
        dependencies.setdefault("skills", SkillStore(tmp_path / "skills"))
        dependencies.setdefault("conversation_files", conversation_files)
        dependencies.setdefault("artifacts", ArtifactStore(tmp_path / "artifacts", tmp_path / "vc"))
        dependencies.setdefault("routine_store", FileRoutineStore(
            tmp_path / "routine_store", delete_history=conversation_files.delete_conversation,
        ))
        return await aiohttp_client(create_app(**dependencies), headers=HEADERS)

    return start
