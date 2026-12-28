import pytest

from agent_runtime import AgentFactory
from agents import AgentProfileStore
from conversations import ConversationFiles
from utility_models import VisionModel
from routines import RoutineStore
from settings import SettingsFile
from skills import SkillStore
from tool_catalog import ToolCatalog
from tools import MemoryStore

from tests.fake_api import FakeApi

from tests.provider_clients import provider_client
from tests.unit.tool_catalog.support import make_catalog


@pytest.fixture
def profiles(tmp_path) -> AgentProfileStore:
    return AgentProfileStore(tmp_path / "agent_profiles")


@pytest.fixture
def skills(tmp_path) -> SkillStore:
    return SkillStore(tmp_path / "skills")


@pytest.fixture
def routine_store(tmp_path) -> RoutineStore:
    return RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=ConversationFiles(tmp_path / "conversations").delete_conversation)


@pytest.fixture
def vision(tmp_path) -> VisionModel:
    return VisionModel(SettingsFile(tmp_path), lambda _name: provider_client(FakeApi()))


@pytest.fixture
def catalog(tmp_path, profiles, routine_store, vision) -> ToolCatalog:
    return make_catalog(tmp_path, routine_store, profiles, vision)


@pytest.fixture
def categories(catalog):
    return catalog.categories


@pytest.fixture
def factory(tmp_path, profiles, skills, catalog) -> AgentFactory:
    return AgentFactory(
        profiles=profiles, skills=skills, tool_categories=catalog.categories, base_tools=catalog.base_tools,
        memory=MemoryStore(tmp_path / "memory.json"), get_client=lambda _name: provider_client(FakeApi()),
    )
