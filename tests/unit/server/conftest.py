"""Build the real server app with fakes for the services it reaches outside the process.

The store fixtures open the same folders the app uses, so a test can set up and check state on disk.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agents import AgentProfileStore
from tests.catalog_entries import STANDARD_INTEGRATIONS
from artifacts import ArtifactStore
from conversations import ConversationFiles
from providers import ConnectedProviders
from routines import RoutineStore
from server import build_app
from settings import AppConfig, SettingsFile
from skills import SkillStore

from tests.fake_llm_server import chat_completions_app, fake_model_settings
from tests.unit.server.support import (
    HEADERS, FakeIntegrationService, app_config, supervisor_not_running,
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
def routine_store(tmp_path: Path, conversation_files: ConversationFiles) -> RoutineStore:
    return RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=conversation_files.delete_conversation)


@pytest.fixture
def sockets_dir(tmp_path: Path) -> Path:
    return tmp_path / "sockets"


@pytest.fixture
def start_server(aiohttp_server, aiohttp_client, config, sockets_dir):
    """Start the app with test doubles, connected to a server that answers with *model* when one is given.

    The app keeps its stores in the config's temp folders.
    """

    async def start(config=config, *, model=None, **dependencies):
        dependencies.setdefault("ollama_host", None)
        dependencies.setdefault("routine_notifier", None)
        dependencies.setdefault("integrations", FakeIntegrationService())
        dependencies.setdefault("integration_catalog", dict(STANDARD_INTEGRATIONS))
        dependencies.setdefault("external_url", None)
        dependencies.setdefault("supervisor", supervisor_not_running)
        settings = SettingsFile(Path(config.settings.home_dir))
        if model is not None:
            server = await aiohttp_server(chat_completions_app(model), shutdown_timeout=0.1)
            settings.save(fake_model_settings(str(server.make_url("/v1"))))
        dependencies.setdefault("providers", ConnectedProviders(settings, sockets_dir=sockets_dir))
        return await aiohttp_client(build_app(config, **dependencies), headers=HEADERS)

    return start

