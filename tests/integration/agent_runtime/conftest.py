"""Use real profiles, skills, hooks, scopes, history, runners, and disk writers.

Only provider I/O, browser I/O, category discovery, and storage locations are
substituted. This directory deliberately does not inherit the agent core unit suite's
legacy history/event compatibility fixture.
"""

from contextlib import asynccontextmanager

import pytest_asyncio

from events import get_conversation_id, get_current_agent_id
from agent_runtime import AgentFactory, AgentRuntime, AgentRunner, LLMCompactionStrategy
from agents import AgentProfileStore
from artifacts import ArtifactStore
from settings import SettingsFile, load_config
from conversations import ConversationFiles, ConversationStore
from goals import GoalRunExtension, GoalStore
from providers import VisionModel
from routines import FileRoutineStore
from skills import SkillStore

from ._support import Harness, ScriptedProvider


@pytest_asyncio.fixture
async def harness(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("OMNIDECK_HOME_DIR", str(state))
    load_config.cache_clear()
    config = load_config()
    config.virtual_computer.home_dir = str(tmp_path / "home")
    config.parallel.enabled = False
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

    factory = AgentFactory(
        profiles=profiles, skills=skills, tool_categories=categories, get_provider=lambda _name: h.provider,
        vision=VisionModel(settings, lambda _name: h.provider),
    )
    goals = GoalStore(files.root)

    async def keep_model_loaded(_model):
        pass

    def compaction(threshold):
        return LLMCompactionStrategy(
            threshold=threshold, get_provider=factory.provider, unload_model=keep_model_loaded, settings=settings,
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
                **kwargs, "agent_id": get_current_agent_id(),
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

    manager = AgentRuntime(
        AgentRunner(
            factory=factory, conversation_files=files, settings=settings,
            browser_runtime=BrowserService(), compaction=compaction,
        ),
        resolve_profile=factory.resolve_profile, conversations=ConversationStore(files), artifacts=artifacts,
        shutdown_timeout=0.1, extensions=[GoalRunExtension(goals, enabled=lambda: True)],
    )
    h = Harness(
        manager, provider, home,
        FileRoutineStore(tmp_path / "routines", delete_history=files.delete_conversation),
        config, goals, factory, settings, profiles, skills, files, artifacts, categories_by_id,
    )
    try:
        yield h
    finally:
        await manager.close()
        load_config.cache_clear()
