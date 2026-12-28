"""Use real profiles, skills, hooks, scopes, history, runners, and disk writers.

Only provider I/O, browser I/O, category discovery, and storage locations are
substituted. This directory deliberately does not inherit the agent core unit suite's
legacy history/event compatibility fixture.
"""

from contextlib import asynccontextmanager

import pytest_asyncio

from agent_runtime import AgentFactory, AgentRuntime, current_conversation_id, publish_current
from agents import AgentProfileStore
from artifacts import ArtifactStore
from settings import BrowserToolsConfig, SettingsFile
from conversations import ConversationFiles, ConversationStore
from goals import GoalRunExtension, GoalStore
from utility_models import VisionModel
from routines import RoutineStore, make_routine_tools
from skills import SkillStore
from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, MemoryStore

from tests.fake_llm_server import MODEL_PROVIDER
from tests.no_integrations import no_integrations
from tests.unit.server.support import FakeIntegrationService, app_config

from tests.provider_clients import provider_client

from ._support import Harness, ScriptedApi



async def _no_browser():
    raise AssertionError("The harness browser tools are never called")

@pytest_asyncio.fixture
async def harness(request, tmp_path):
    """The harness runs one tool at a time unless a test parametrizes it with a parallel tool limit."""
    async with _open_harness(tmp_path, max_parallel_tools=getattr(request, "param", 1)) as h:
        yield h


@asynccontextmanager
async def _open_harness(tmp_path, *, max_parallel_tools):
    state = tmp_path / "state"
    home = tmp_path / "home"
    home.mkdir()
    settings = SettingsFile(state)
    settings.save({
        "compaction_provider": MODEL_PROVIDER, "compaction_model": "summary", "compaction_options": {},
    })
    profiles = AgentProfileStore(state / "agent_profiles")
    skills = SkillStore(state / "skills")
    files = ConversationFiles(state / "conversations")
    artifacts = ArtifactStore(state / "artifacts", home)

    api = ScriptedApi()
    categories_by_id = {}

    async def categories(*_args):
        return categories_by_id

    routines = RoutineStore(tmp_path / "routines", default_timezone="UTC", delete_history=files.delete_conversation)
    memory = MemoryStore(state / "memory.json")
    catalog = ToolCatalog(
        container_home=home, current_browser=_no_browser, browser_config=BrowserToolsConfig(), fetch_dir=home, conversations_dir=files.root, conversation_id=current_conversation_id, publish=publish_current, vision=VisionModel(settings, lambda _name: provider_client(h.api)),
        memory=memory, custom_tools=CustomToolRegistry(state / "registry.json", home / "scripts"), planning_tools=make_routine_tools(routines, profiles),
        custom_tools_enabled=lambda: False, desktop=None, invoke=FakeIntegrationService().invoke,
    )
    factory = AgentFactory(
        profiles=profiles, skills=skills, tool_categories=categories, base_tools=catalog.base_tools,
        memory=memory, get_client=lambda _name: provider_client(h.api),
    )
    goals = GoalStore(files.root)

    class BrowserService:
        def __init__(self):
            self.conversations = set()

        @asynccontextmanager
        async def execution(
            self, *, conversation_id, execution_id, parent_execution_id, execution_resources, conversation_resources,
            **kwargs,
        ):
            h.browser_calls.append({
                **kwargs, "agent_id": execution_id,
                "conversation_id": current_conversation_id(),
            })
            execution_resources.callback(h.exited_agents.append, execution_id)
            if conversation_id not in self.conversations:
                self.conversations.add(conversation_id)
                conversation_resources.callback(self.conversations.discard, conversation_id)
                conversation_resources.callback(h.exited_conversations.append, conversation_id)
                for cleanup in h.conversation_cleanups:
                    conversation_resources.push_async_callback(cleanup, conversation_id)
            yield

        async def close(self):
            pass

    browser = BrowserService()
    manager = AgentRuntime(
        factory=factory, settings=settings,
        conversations=ConversationStore(files), artifacts=artifacts, browser_runtime=browser,
        integration_cache=no_integrations(), container_home=home, max_parallel_tools=max_parallel_tools,
        spill_dir=state, extensions=[GoalRunExtension(goals, enabled=lambda: True)],
    )
    h = Harness(
        manager, api, home,
        routines,
        app_config(state, home), goals, factory, settings, profiles, skills, files, artifacts, memory, categories_by_id,
    )
    try:
        yield h
    finally:
        await manager.close()
