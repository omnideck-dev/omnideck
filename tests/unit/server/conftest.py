"""Build the real server app with fakes for the services it reaches outside the process."""

from __future__ import annotations

from pathlib import Path

import pytest

from agents import AgentProfileStore
from brokering import STANDARD_INTEGRATIONS
from artifacts import ArtifactStore
from conversations import ConversationFiles
from integrations import IntegrationConnectionCache
from routines import FileRoutineStore
from server import create_app
from settings import AppConfig, SettingsFile
from skills import SkillStore

from tests.unit.server.support import HEADERS, FakeIntegrationService, StubProviders, app_config, supervisor_not_running


@pytest.fixture
def settings(tmp_path: Path) -> SettingsFile:
    return SettingsFile(tmp_path)


@pytest.fixture
def profiles(tmp_path: Path) -> AgentProfileStore:
    return AgentProfileStore(tmp_path / "agent_profiles")


@pytest.fixture
def skills(tmp_path: Path) -> SkillStore:
    return SkillStore(tmp_path / "skills")


@pytest.fixture
def conversation_files(tmp_path: Path) -> ConversationFiles:
    return ConversationFiles(tmp_path / "conversations")


@pytest.fixture
def vc_dir(tmp_path: Path) -> Path:
    home = tmp_path / "vc"
    home.mkdir(exist_ok=True)
    return home.resolve()


@pytest.fixture
def config(tmp_path: Path, vc_dir: Path) -> AppConfig:
    return app_config(tmp_path, vc_dir)


@pytest.fixture
def artifacts(tmp_path: Path, vc_dir: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "artifacts", vc_dir)


@pytest.fixture
def routine_store(tmp_path: Path, conversation_files: ConversationFiles) -> FileRoutineStore:
    return FileRoutineStore(tmp_path / "routine_store", delete_history=conversation_files.delete_conversation)


@pytest.fixture
def start_server(aiohttp_client, config, settings, profiles, skills, conversation_files, artifacts, routine_store):
    """Start ``create_app`` with test doubles and every store on the test's temp folder."""

    async def start(**dependencies):
        dependencies.setdefault("config", config)
        dependencies.setdefault("ollama_host", None)
        dependencies.setdefault("routine_notifier", None)
        dependencies.setdefault("integrations", FakeIntegrationService())
        dependencies.setdefault("integration_cache", IntegrationConnectionCache(dependencies["integrations"]))
        dependencies.setdefault("integration_catalog", {entry.slug: entry for entry in STANDARD_INTEGRATIONS})
        dependencies.setdefault("external_url", None)
        dependencies.setdefault("supervisor", supervisor_not_running)
        dependencies.setdefault("providers", StubProviders())
        dependencies.setdefault("settings", settings)
        dependencies.setdefault("profiles", profiles)
        dependencies.setdefault("skills", skills)
        dependencies.setdefault("conversation_files", conversation_files)
        dependencies.setdefault("artifacts", artifacts)
        dependencies.setdefault("routine_store", routine_store)
        return await aiohttp_client(create_app(**dependencies), headers=HEADERS)

    return start

