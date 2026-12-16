"""External service doubles and drivers; never replace runtime orchestration."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict, deque
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

from agent_runtime import AgentFactory, AgentRuntime, AgentRunRequest
from agents import AgentProfile, AgentProfileStore
from artifacts import ArtifactStore
from providers import ChatMessage, ChatResponse, ModelInfo, TokenUsage, ToolCall, ToolCallFunction
from agent_runtime import current_conversation_id
from agent_core import get_execution_context
from settings import SettingsFile
from skills import SkillRecord, SkillStore
from tool_catalog import ToolCategory
from tools import MemoryStore
from conversations import ConversationFiles
from goals import GoalStore
from providers import ModelInfo
from tests.fake_api import FakeApi
from tests.provider_clients import provider_client
from tests.unit.server.support import FakeIntegrationService, supervisor_not_running
from server import build_app
from routines import RoutineStore


def reply(content="done", *, calls=()):
    return ChatResponse(
        message=ChatMessage(content=content, tool_calls=list(calls)),
        usage=TokenUsage(prompt_tokens=50, completion_tokens=10),
        done_reason="tool_calls" if calls else "stop",
    )


def call(tool_name, **arguments):
    return ToolCall(function=ToolCallFunction(name=tool_name, arguments=arguments))


class ScriptedApi:
    request_format = "openai_chat"

    def __init__(self):
        self.scripts = defaultdict(deque)
        self.requests = []

    def plan(self, model, *steps):
        self.scripts[model].extend(steps)

    def take(self, kwargs):
        execution = get_execution_context()
        request = {
            "parent_execution_id": execution.parent.execution_id if execution is not None and execution.parent is not None else None,
            **deepcopy({key: value for key, value in kwargs.items() if key != "tools"}),
            "tools": [tool.__name__ for tool in (kwargs.get("tools") or [])],
            "agent_id": execution.execution_id if execution is not None else None,
            "conversation_id": current_conversation_id(),
        }
        self.requests.append(request)
        if not self.scripts[kwargs["model"]]:
            raise RuntimeError(f"Unscripted client call: {kwargs['model']}")
        return request, self.scripts[kwargs["model"]].popleft()

    async def chat_stream(self, **kwargs):
        request, step = self.take(kwargs)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            async for chunk in step(request):
                yield chunk
        elif isinstance(step, list):
            for chunk in step:
                yield chunk
        else:
            yield step

    async def chat(self, **kwargs):
        _request, step = self.take(kwargs)
        if isinstance(step, Exception):
            raise step
        return step

    async def list_models(self):
        return [ModelInfo.from_listing(name, "openai_chat", {"supports_thinking": True}) for name in self.scripts]

    def invalidate_model_cache(self):
        pass


def fake_api():
    """A fresh FakeApi that follows the e2e instruction protocol."""
    return FakeApi()


class HarnessProviders:
    """Hand a client around the harness's current fake API to every provider name the app asks for."""

    def __init__(self, harness):
        self._harness = harness

    def get_client(self, _provider_name):
        return provider_client(self._harness.api)

    def reset_client(self, _provider_name=None):
        pass


class WrappedApi:
    """Observe a fake API's calls without changing what it returns."""

    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    async def chat_stream(self, **kwargs):
        async for chunk in self.inner.chat_stream(**kwargs):
            yield chunk

    async def chat(self, **kwargs):
        return await self.inner.chat(**kwargs)


@dataclass
class Harness:
    manager: AgentRuntime
    api: object
    home: Path
    store: RoutineStore
    config: object
    goals: GoalStore
    factory: AgentFactory
    settings: SettingsFile
    profiles: AgentProfileStore
    skills: SkillStore
    files: ConversationFiles
    artifacts: ArtifactStore
    memory: MemoryStore
    categories: dict = field(default_factory=dict)
    browser_calls: list = field(default_factory=list)
    exited_agents: list = field(default_factory=list)
    exited_conversations: list = field(default_factory=list)
    conversation_cleanups: list = field(default_factory=list)

    def goal(self, conversation_id: str, objective: str, profile_id: str = "leaf"):
        """Start a goal in a new chat the way the goal dialog does."""
        self.files.ensure_conversation(conversation_id, title=objective, profile_id=profile_id)
        return self.goals.create(conversation_id, objective)

    def profile(self, identifier="leaf", **options):
        values = dict(
            id=identifier, name=identifier.upper(), provider="scripted",
            model=identifier, system_prompt=f"system:{identifier}",
            allow_spawn=False, allow_load_skills=False,
            context_window=100_000, max_iterations=10,
        )
        values.update(options)
        return self.profiles.save(AgentProfile(**values))

    def skill(self, identifier, *tools):
        self.categories[identifier] = ToolCategory(
            identifier, identifier, "Contract fixture tools", list(tools),
        )
        return self.skills.save(SkillRecord(
            id=identifier, name=identifier, prompt=f"guidance:{identifier}",
            tool_categories=[identifier],
        ))

    async def start(self, profile="leaf", *, conversation="contract", message="input", attachments=None):
        info = await self.manager.start(AgentRunRequest(
            conversation_id=conversation, profile_id=profile,
            message=message, attachments=attachments,
        ))
        return info, info.events(after_seq=0)

    async def run(self, profile="leaf", **kwargs):
        info, stream = await self.start(profile, **kwargs)
        records = await collect(stream)
        assert all(record.run_id == info.run_id for record in records)
        matching = [r for r in self.api.requests if r["conversation_id"] == info.conversation_id]
        assert matching
        assert [r.seq for r in records] == list(range(1, len(records) + 1))
        return [r.event for r in records]


def app_for(h):
    """The real application with its state in the harness folders and a client around the harness fake API for every model."""
    config = h.config.model_copy(update={
        "routines": h.config.routines.model_copy(update={"routines_dir": str(h.home.parent / "routines")}),
    })
    return build_app(
        config, providers=HarnessProviders(h), integrations=FakeIntegrationService(),
        supervisor=supervisor_not_running, integration_catalog={}, external_url=None,
        ollama_host=None, routine_notifier=None,
    )


async def chat(client, **request):
    """Send one chat message and read every record of the run it starts."""
    response = await client.post("/api/chat", json={"conversation_id": "contract", "profile_id": "leaf", **request})
    assert response.status == 200, await response.text()
    return [json.loads(line) for line in (await asyncio.wait_for(response.text(), 5)).splitlines()]


SAME_ORIGIN = {"X-Requested-With": "XMLHttpRequest"}


async def collect(stream):
    async def drain():
        return [record async for record in stream]
    return await asyncio.wait_for(drain(), timeout=5)


def payloads(events, kind):
    return [event.payload for event in events if event.payload.type == kind]


def assert_lifecycle(events, statuses):
    starts = payloads(events, "agent_started")
    ends = payloads(events, "agent_completed")
    assert len(starts) == len(ends) == len(statuses)
    assert {p.agent_id for p in starts} == {p.agent_id for p in ends}
    assert {p.agent_name: p.status for p in ends} == statuses
    assert len(payloads(events, "turn_end")) == 1
    assert events[-1].payload.type == "turn_end"
    assert len({event.id for event in events}) == len(events)
