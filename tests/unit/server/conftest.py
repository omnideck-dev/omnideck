"""Build the real server app with fakes for the services it reaches outside the process.

The store fixtures open the same folders the app uses, so a test can set up and check state on disk.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agents import AgentProfileStore
from brokering import STANDARD_INTEGRATIONS
from artifacts import ArtifactStore
from conversations import ConversationFiles
from routines import FileRoutineStore
from server import build_app
from settings import AppConfig, SettingsFile
from skills import SkillStore

from tests.unit.server.support import (
    HEADERS, FakeIntegrationService, StubProviders, app_config, supervisor_not_running,
)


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
    return FileRoutineStore(tmp_path / "routines", delete_history=conversation_files.delete_conversation)


@pytest.fixture
def start_server(aiohttp_client, config):
    """Start the app with test doubles. The app keeps its stores in the config's temp folders."""

    async def start(config=config, **dependencies):
        dependencies.setdefault("ollama_host", None)
        dependencies.setdefault("routine_notifier", None)
        dependencies.setdefault("integrations", FakeIntegrationService())
        dependencies.setdefault("integration_catalog", {entry.slug: entry for entry in STANDARD_INTEGRATIONS})
        dependencies.setdefault("external_url", None)
        dependencies.setdefault("supervisor", supervisor_not_running)
        dependencies.setdefault("providers", StubProviders())
        return await aiohttp_client(build_app(config, **dependencies), headers=HEADERS)

    return start

