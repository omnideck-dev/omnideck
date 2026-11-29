"""Use real profiles, skills, hooks, scopes, history, runners, and disk writers.

Only provider I/O, browser I/O, category discovery, and storage locations are
substituted. This directory deliberately does not inherit the agent core unit suite's
legacy history/event compatibility fixture.
"""

from contextlib import asynccontextmanager

import pytest_asyncio

from events import get_conversation_id, publish_event
from agent_runtime import AgentFactory, AgentRuntime, AgentRunner, LLMCompactionStrategy
from agents import AgentProfileStore
from artifacts import ArtifactStore
from settings import BrowserToolsConfig, SettingsFile
from conversations import ConversationFiles, ConversationStore
from goals import GoalRunExtension, GoalStore
from providers import VisionModel
from routines import FileRoutineStore
from skills import SkillStore
from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, MemoryStore

from tests.unit.server.support import FakeIntegrationService, app_config

from ._support import Harness, ScriptedProvider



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
        "compaction_provider": "scripted", "compaction_model": "summary", "compaction_options": {},
    })
    profiles = AgentProfileStore(state / "agent_profiles")
    skills = SkillStore(state / "skills")
    files = ConversationFiles(state / "conversations")
    artifacts = ArtifactStore(state / "artifacts", home)

    provider = ScriptedProvider()
    categories_by_id = {}

    async def categories(*_args):
        return categories_by_id

    routines = FileRoutineStore(tmp_path / "routines", delete_history=files.delete_conversation)
    memory = MemoryStore(state / "memory.json")
    catalog = ToolCatalog(
        container_home=home, current_browser=_no_browser, browser_config=BrowserToolsConfig(), fetch_dir=home, conversations_dir=files.root, conversation_id=get_conversation_id, publish=publish_event, vision=VisionModel(settings, lambda _name: h.provider),
        memory=memory, custom_tools=CustomToolRegistry(state / "registry.json", home / "scripts"), routines=routines, profiles=profiles,
        custom_tools_enabled=lambda: False, desktop=None, invoke=FakeIntegrationService().invoke,
    )
    factory = AgentFactory(
        profiles=profiles, skills=skills, tool_categories=categories, base_tools=catalog.base_tools,
        memory=memory, get_provider=lambda _name: h.provider,
    )
    goals = GoalStore(files.root)

    async def keep_model_loaded(_model):
        pass

    def compaction(threshold, publish):
        return LLMCompactionStrategy(
            threshold=threshold, get_provider=factory.provider, unload_model=keep_model_loaded, settings=settings,
            publish=publish,
        )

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
                "conversation_id": get_conversation_id(),
            })
            execution_resources.callback(h.exited_agents.append, execution_id)
            if conversation_id not in self.conversations:
                self.conversations.add(conversation_id)
                conversation_resources.callback(self.conversations.discard, conversation_id)
                conversation_resources.callback(h.exited_conversations.append, conversation_id)
            yield

        async def close(self):
            pass

    browser = BrowserService()
    manager = AgentRuntime(
        AgentRunner(
            factory=factory, conversation_files=files, settings=settings,
            browser_runtime=browser, container_home=home, max_parallel_tools=max_parallel_tools, compaction=compaction,
            spill_dir=state,
        ),
        resolve_profile=factory.resolve_profile, conversations=ConversationStore(files), artifacts=artifacts,
        browser_runtime=browser,
        shutdown_timeout=0.1, extensions=[GoalRunExtension(goals, enabled=lambda: True)],
    )
    h = Harness(
        manager, provider, home,
        routines,
        app_config(state, home), goals, factory, settings, profiles, skills, files, artifacts, memory, categories_by_id,
    )
    try:
        yield h
    finally:
        await manager.close()
