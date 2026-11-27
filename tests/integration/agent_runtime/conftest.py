"""Use real profiles, skills, hooks, scopes, history, runners, and disk writers.

Only provider I/O, browser I/O, category discovery, and storage locations are
substituted. This directory deliberately does not inherit the agent core unit suite's
legacy history/event compatibility fixture.
"""

from contextlib import asynccontextmanager

import pytest_asyncio

from events import get_conversation_id, get_current_agent_id
from agent_runtime import AgentFactory, AgentRuntime, AgentRunner, LLMCompactionStrategy
from settings import load_config
from conversations import conversations_dir
from goals import GoalRunExtension, GoalStore
from providers import reset_provider
from settings import save_settings
from routines import FileTaskStore

from ._support import Harness, ScriptedProvider


@pytest_asyncio.fixture
async def harness(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIDECK_HOME_DIR", str(tmp_path / "state"))
    load_config.cache_clear()
    config = load_config()
    config.virtual_computer.home_dir = str(tmp_path / "home")
    config.parallel.enabled = False
    home = tmp_path / "home"
    home.mkdir()
    save_settings({
        "compaction_provider": "scripted", "compaction_model": "summary", "compaction_options": {},
    })

    provider = ScriptedProvider()
    categories_by_id = {}

    async def categories(*_args):
        return categories_by_id

    factory = AgentFactory(get_provider=lambda _name: h.provider, tool_categories=categories)
    goals = GoalStore(conversations_dir())

    async def keep_model_loaded(_model):
        pass

    def compaction(threshold):
        return LLMCompactionStrategy(threshold=threshold, get_provider=factory.provider, unload_model=keep_model_loaded)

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
        AgentRunner(factory=factory, browser_runtime=BrowserService(), compaction=compaction),
        shutdown_timeout=0.1, extensions=[GoalRunExtension(goals, enabled=lambda: True)],
    )
    h = Harness(manager, provider, home, FileTaskStore(tmp_path / "routines"), config, goals, factory, categories_by_id)
    try:
        yield h
    finally:
        await manager.close()
        reset_provider()
        load_config.cache_clear()
