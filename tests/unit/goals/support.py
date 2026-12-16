"""Shared helpers that drive goals through the store's real transitions."""

from __future__ import annotations

import asyncio
import functools
from dataclasses import dataclass, replace
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agent_core import Agent, AgentCapabilities, AgentExecutor, ExecutionContext
from providers import ChatMessage, ChatResponse, ToolCall, ToolCallFunction
from agent_runtime import AgentFactory, AgentRunRequest, AgentRuntime, RunView
from agents import AgentProfile, AgentProfileStore
from tests.fake_api import FakeApi
from settings import SettingsFile
from skills import SkillStore
from tools import MemoryStore
from tests.no_skills import no_skills
from tests.no_browser import NoBrowser
from tests.no_integrations import no_integrations
from tests.provider_clients import ListsNoModels, provider_client
from artifacts import ArtifactStore
from conversations import ConversationFiles, ConversationHistory, ConversationStore
from events import ExecutionControl
from goals import Goal, GoalChoice, GoalQuestionChange, GoalRunExtension, GoalStep, GoalStore, GoalWorkSource


def conversation_files(root: Path) -> ConversationFiles:
    return ConversationFiles(root / "conversations")


async def no_tool_categories(_connections: Any) -> dict:
    return {}


def make_factory(root: Path, get_provider: Any, base_tools: Any = ()) -> AgentFactory:
    """An AgentFactory whose profiles live under *root*."""
    return AgentFactory(
        profiles=AgentProfileStore(root / "agent_profiles"),
        skills=SkillStore(root / "skills"),
        tool_categories=no_tool_categories,
        base_tools=base_tools,
        memory=MemoryStore(root / "memory.json"),
        get_client=lambda name: provider_client(get_provider(name)),
    )


def make_runtime(root: Path, *, provider: Any = None, **kwargs: Any) -> AgentRuntime:
    """An AgentRuntime whose chats and artifacts live under *root*, answering with *provider*."""
    AgentProfileStore(root / "agent_profiles").save(
        AgentProfile(id="assistant", name="Test", provider="fake", model="fake-model"),
    )
    kwargs.setdefault("browser_runtime", NoBrowser())
    kwargs.setdefault("integration_cache", no_integrations())
    model = provider if provider is not None else FakeApi()
    kwargs.setdefault("factory", make_factory(root, lambda _provider: model))
    return AgentRuntime(
        settings=SettingsFile(root),
        conversations=ConversationStore(conversation_files(root)),
        artifacts=ArtifactStore(root / "artifacts", root / "vc"),
        container_home=root / "vc",
        max_parallel_tools=1,
        spill_dir=root,
        **kwargs,
    )


def create(store: GoalStore, conversation: str = "chat", objective: str = "Plan the family reunion") -> Goal:
    return store.create(conversation, objective)


def future(days: int = 1) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def past(minutes: int = 5) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def with_plan(store: GoalStore, goal: Goal, *steps: GoalStep) -> Goal:
    """Give the goal a plan the way the user's editor does."""
    current = store.get(goal.id)
    plan = list(steps) or [GoalStep(id="book", title="Book the park pavilion", status="in_progress")]
    return store.update(goal.id, current.revision, plan=plan)


def claim_wake(store: GoalStore, goal: Goal, claim_id: str = "claim") -> Goal:
    """Take the goal's due wake the way the scheduler does."""
    current = store.get(goal.id)
    claimed = store.claim(goal.id, current.next.id, claim_id, datetime.now(timezone.utc))
    assert claimed is not None
    return claimed


def choose(store: GoalStore, goal: Goal, claim_id: str = "claim", **fields) -> Goal:
    """Save the agent's next action inside a run that owns the goal."""
    current = store.get(goal.id)
    return store.choose(goal.id, GoalChoice.model_validate({"note": "Did some work.", **fields}),
                        claim_id=claim_id, expected_revision=current.revision)


def ask(store: GoalStore, goal: Goal, claim_id: str = "claim", question_id: str = "day",
        text: str = "Which day works for the reunion?") -> Goal:
    current = store.get(goal.id)
    return store.update_questions(goal.id, [GoalQuestionChange(id=question_id, label=question_id, question=text)],
                                  current.revision, claim_id=claim_id)


def chat_turn(store: GoalStore, goal: Goal, claim_id: str = "turn") -> Goal:
    claimed = store.claim_for_turn(goal.id, claim_id)
    assert claimed is not None
    return claimed


def waiting(store: GoalStore, goal: Goal, question_id: str = "day",
            text: str = "Which day works for the reunion?") -> Goal:
    """A goal that asked one question and waits for its answer."""
    chat_turn(store, goal, "setup")
    ask(store, goal, "setup", question_id, text)
    choose(store, goal, "setup", action="wait_for_input", question_ids=[question_id])
    finished = store.finish_run(goal.id, "setup", "setup-run", "success")
    assert finished is not None
    return finished


def scheduled(store: GoalStore, goal: Goal, at: str | None = None) -> Goal:
    """A goal whose agent scheduled its next run for later."""
    if not store.get(goal.id).plan:
        with_plan(store, goal)
    chat_turn(store, goal, "setup")
    choose(store, goal, "setup", action="schedule", at=at or future())
    finished = store.finish_run(goal.id, "setup", "setup-run", "success")
    assert finished is not None
    return finished


def completed(store: GoalStore, goal: Goal, outcome: str = "Booked the pavilion for June 14.") -> Goal:
    chat_turn(store, goal, "setup")
    choose(store, goal, "setup", action="complete", outcome=outcome)
    finished = store.finish_run(goal.id, "setup", "setup-run", "success")
    assert finished is not None
    return finished


def failed(store: GoalStore, goal: Goal, message: str = "Rate limit reached (429).") -> Goal:
    """A goal whose wake run failed before the agent chose anything."""
    claim_wake(store, goal, "setup")
    finished = store.finish_run(goal.id, "setup", "setup-run", "error", error=message)
    assert finished is not None
    return finished


def root_context(conversation: str = "chat") -> ExecutionContext:
    return ExecutionContext(
        execution_id="root.agent", agent_name="Agent", conversation_id=conversation,
        event_sink=ConversationHistory(conversation_id=conversation), control=ExecutionControl(asyncio.Event()),
    )


@dataclass(frozen=True)
class _Run:
    run_id: str
    conversation_id: str

    def check_stop(self) -> None:
        return None

    def chat_events(self) -> list[dict[str, Any]]:
        return []


async def _tools(store: GoalStore, request: AgentRunRequest, run: RunView, enabled) -> dict:
    additions = await GoalRunExtension(store, enabled=enabled).before_run(request, run)
    if additions is None:
        return {}
    (skill,) = additions.skills
    return {tool.__name__: tool for tool in skill.tools}


class _StartRecorder:
    def __init__(self) -> None:
        self.requests: list[AgentRunRequest] = []
        self.conversations = SimpleNamespace(files=SimpleNamespace(load_conversation_profile=lambda _chat: "test"))

    def active_for_conversation(self, _conversation_id: str) -> None:
        return None

    async def start(self, request: AgentRunRequest):
        self.requests.append(request)
        return SimpleNamespace(wait=_finished)


async def _finished() -> None:
    return None


async def wake_tools(store: GoalStore, goal: Goal, *, enabled=lambda: True) -> dict:
    """The goal tools the root agent of the goal's due wake run gets, after the scheduler claims it."""
    runtime = _StartRecorder()
    source = GoalWorkSource(store, runtime, enabled=enabled, on_change=lambda: None)
    (work,) = [item for item in source.pending(datetime.now(timezone.utc)) if item.target == goal.conversation_id]
    await (await work.dispatch())
    (request,) = runtime.requests
    return await _tools(store, request, _Run("wake-run", goal.conversation_id), enabled)


async def goal_tools(store: GoalStore, goal: Goal, claim_id: str = "claim", *, enabled=lambda: True) -> dict:
    """The goal tools a chat turn's root agent gets. The turn claims the goal as *claim_id*."""
    request = AgentRunRequest(goal.conversation_id, "How is it going?", None, "test")
    return await _tools(store, request, _Run(claim_id, goal.conversation_id), enabled)


class _ScriptedApi(ListsNoModels):
    def __init__(self, responses: list[ChatResponse]) -> None:
        self._responses = responses

    async def chat(self, **_kwargs: Any) -> ChatResponse:
        return self._responses.pop(0)

    async def chat_stream(self, **kwargs: Any):
        yield await self.chat(**kwargs)


async def run_tool(tool, arguments: dict) -> str:
    """Run one model-requested call of *tool* through the agent loop and return the text the model reads."""
    bound = root_context()
    history = ConversationHistory(conversation_id=bound.conversation_id)
    provider = _ScriptedApi([
        ChatResponse(
            message=ChatMessage(content=None, tool_calls=[
                ToolCall(id="call_1", function=ToolCallFunction(name=tool.__name__, arguments=arguments)),
            ]),
            done_reason="tool_calls",
        ),
        ChatResponse(message=ChatMessage(content="done"), done_reason="stop"),
    ])
    agent = Agent(name="Agent", instruction="", provider="test", model="test", options={})
    result = await AgentExecutor().execute(
        hooks=[], max_parallel_tools=1, history=history, agent=agent, capabilities=AgentCapabilities([tool], skill_resolver=no_skills), client=provider_client(provider),
        context=replace(bound, event_sink=history),
    )
    result.raise_for_status()
    (tool_result,) = [event for event in history.scoped_events if event["type"] == "tool_result"]
    return tool_result["content"]


async def call(tool, **arguments) -> str:
    """Call a tool the way the agent loop does; raise ValueError when the loop rejects its arguments."""
    text = await run_tool(tool, arguments)
    if text.startswith("Argument validation failed: "):
        raise ValueError(text)
    return text


async def received_arguments(tool, arguments: dict) -> dict:
    """Return the arguments the agent loop would pass to *tool* after validating the model's JSON."""
    received: dict = {}

    @functools.wraps(tool)
    def recorder(**kwargs: Any) -> str:
        received.update(kwargs)
        return "ran"

    text = await run_tool(recorder, arguments)
    if text != "ran":
        raise ValueError(text)
    return received


def due_goals(store: GoalStore, now: datetime | str | None = None) -> list[Goal]:
    """The planned wakes whose time has come, as the scheduler would see them."""
    moment = datetime.fromisoformat(now) if isinstance(now, str) else now or datetime.now(timezone.utc)
    return [goal for goal in store.wakes() if datetime.fromisoformat(goal.next.at) <= moment]


def question(store: GoalStore, goal_id: str, question_id: str):
    """One of a goal's questions, read through the goal."""
    goal = store.get(goal_id)
    assert goal is not None
    return next((item for item in goal.questions if item.id == question_id), None)
