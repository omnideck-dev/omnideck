from functools import partial
from unittest.mock import MagicMock

import pytest

from agent_runtime import AgentFactory
from agents import AgentProfileStore
from conversations import ConversationFiles
from providers import VisionModel
from routines import FileRoutineStore
from settings import SettingsFile
from skills import SkillStore
from tool_catalog import tool_categories

from tests.unit.server.support import FakeIntegrationService


@pytest.fixture
def profiles(tmp_path) -> AgentProfileStore:
    return AgentProfileStore(tmp_path / "agent_profiles")


@pytest.fixture
def skills(tmp_path) -> SkillStore:
    return SkillStore(tmp_path / "skills")


@pytest.fixture
def routine_store(tmp_path) -> FileRoutineStore:
    return FileRoutineStore(tmp_path / "routines", delete_history=ConversationFiles(tmp_path / "conversations").delete_conversation)


@pytest.fixture
def vision(tmp_path) -> VisionModel:
    return VisionModel(SettingsFile(tmp_path), lambda _name: MagicMock())


@pytest.fixture
def categories(profiles, routine_store, vision):
    return partial(
        tool_categories, routines=routine_store, profiles=profiles, custom_tools_enabled=lambda: True, vision=vision,
        invoke=FakeIntegrationService().invoke,
    )


@pytest.fixture
def factory(profiles, skills, categories, vision) -> AgentFactory:
    return AgentFactory(
        profiles=profiles, skills=skills, tool_categories=categories, get_provider=lambda _name: MagicMock(),
        vision=vision,
    )
