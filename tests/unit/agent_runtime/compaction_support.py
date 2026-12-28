"""Run real agent turns with a summary model named in settings, and seed earlier history on disk."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from agent_runtime import AgentFactory, AgentRunRequest
from agents import AgentProfile
from events import AgentEvent
from providers import ChatMessage, ChatResponse, ModelInfo, ToolCall, ToolCallFunction
from tools import MemoryStore
from tests.provider_clients import ListsNoModels, provider_client
from tests.unit.agent_runtime.support import Stores, fixed_categories, make_runtime

CONVERSATION = "c1"
SUMMARY_OPTIONS = {"num_ctx": 32768, "temperature": 0.3}


def reply(content: str | None = None, *calls: tuple[str, dict[str, Any]]) -> ChatResponse:
    """One model reply; a reply with tool calls keeps the turn going."""
    tool_calls = [ToolCall(function=ToolCallFunction(name=name, arguments=arguments)) for name, arguments in calls]
    return ChatResponse(
        message=ChatMessage(content=content, tool_calls=tool_calls or None),
        done_reason="tool_calls" if tool_calls else "stop",
    )


class MainModel(ListsNoModels):
    """The agent's own model: answers with scripted replies and keeps the messages of every call."""

    def __init__(self, *replies: ChatResponse) -> None:
        self.replies = list(replies)
        self.requests: list[list[dict[str, Any]]] = []

    async def chat_stream(self, **kwargs: Any):
        self.requests.append(deepcopy(kwargs["messages"]))
        yield self.replies.pop(0) if self.replies else reply("Done.")

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.requests.append(deepcopy(kwargs["messages"]))
        return self.replies.pop(0) if self.replies else reply("Done.")

    def sees(self, call: int = -1) -> str:
        """Everything one model call was sent, as text."""
        return json.dumps(self.requests[call])


class SummaryModel(ListsNoModels):
    """The compaction model: answers with scripted replies, or numbers its answers, or fails; it keeps every request."""

    def __init__(
        self, *replies: str, error: Exception | None = None, models: Sequence[ModelInfo] = (), done_reason: str = "stop",
    ) -> None:
        self.replies = list(replies)
        self.error = error
        self.done_reason = done_reason
        self.models = list(models)
        self.requests: list[dict[str, Any]] = []

    async def list_models(self) -> list[ModelInfo]:
        return list(self.models)

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.requests.append(deepcopy(kwargs))
        if self.error is not None:
            raise self.error
        if not self.replies:
            return ChatResponse(message=ChatMessage(content=f"summary {len(self.requests)}"), done_reason="stop")
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return ChatResponse(message=ChatMessage(content=text), done_reason=self.done_reason)

    def texts(self) -> list[str]:
        """What the user part of each request asked about."""
        return [request["messages"][1]["content"] for request in self.requests]

    def summary_texts(self) -> list[str]:
        """The summary requests, leaving out the request that merges what the user asked for."""
        return [text for text in self.texts() if "--- Message 1 ---" not in text]

    def intent_texts(self) -> list[str]:
        """The requests that merge what the user asked for."""
        return [text for text in self.texts() if "--- Message 1 ---" in text]


class Providers:
    """Answers the agent's provider and the compaction provider by name, and keeps each name asked for."""

    def __init__(self, main: MainModel, summary: SummaryModel) -> None:
        self._by_name = {"main": provider_client(main), "summary-provider": provider_client(summary)}
        self.asked: list[str] = []

    def get(self, name: str) -> Any:
        self.asked.append(name)
        return self._by_name[name]


def configure_summary_model(stores: Stores, options: dict[str, Any] | None = None) -> None:
    """Name the compaction provider, model and options in settings."""
    stores.settings.save({
        "compaction_provider": "summary-provider",
        "compaction_model": "settings-model",
        "compaction_options": SUMMARY_OPTIONS if options is None else options,
    })


def save_profile(stores: Stores, profile_id: str = "helper", context_window: int = 1000) -> AgentProfile:
    """A profile whose small window and low threshold make compaction run before every model call it can."""
    return stores.profiles.save(AgentProfile(
        id=profile_id, name=profile_id.upper(), provider="main", model="main-model",
        system_prompt="You are helpful.", skills=[], allow_spawn=False, allow_load_skills=False,
        context_window=context_window, compaction_threshold=0.01,
    ))


async def lookup(topic: str) -> str:
    """Look up a fact for the task.

    Args:
        topic: What to look up.
    """
    return FACTS[topic]


FACTS = {
    "venues": "venues.csv has 12 rows",
    "dates": "June 5 is free",
    "booking": "Hall A is booked",
}


@dataclass
class Turn:
    events: list[AgentEvent]

    def payloads(self, event_type: str) -> list[Any]:
        return [event.payload for event in self.events if event.payload.type == event_type]

    def ids(self, event_type: str) -> list[str]:
        return [event.id for event in self.events if event.payload.type == event_type]


async def run_turns(
    stores: Stores,
    main: MainModel,
    summary: SummaryModel,
    *messages: str,
    profile_id: str = "helper",
    tools: Sequence[Callable[..., Any]] = (lookup,),
    providers: Providers | None = None,
) -> list[Turn]:
    """Send each message as one turn through the runtime, the way the chat does."""
    providers = providers if providers is not None else Providers(main, summary)
    factory = AgentFactory(
        profiles=stores.profiles, skills=stores.skills, tool_categories=fixed_categories(), base_tools=tools,
        memory=MemoryStore(stores.files.root.parent / "memory.json"), get_client=providers.get,
    )
    runtime = make_runtime(stores, factory=factory)
    turns = []
    try:
        for message in messages:
            handle = await runtime.start(AgentRunRequest(
                conversation_id=CONVERSATION, message=message, attachments=None, profile_id=profile_id,
            ))
            turns.append(Turn([record.event async for record in handle.events()]))
    finally:
        await runtime.close()
    return turns


ROOT = "root.agent.turn1"


def _event(type_: str, evt_id: str, second: int, agent_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": evt_id, "type": type_, "timestamp": f"2026-01-01T00:{second // 60:02d}:{second % 60:02d}+00:00",
        "conversation_id": CONVERSATION, "agent_id": agent_id, "agent_name": None, "depth": 0, **fields,
    }


def started(evt_id: str, second: int = 0, agent_id: str = ROOT, name: str = "HELPER") -> dict[str, Any]:
    return _event(
        "agent_started", evt_id, second, agent_id, agent_name=name, parent_agent_id=None,
        instruction="", profile_name=name, correlation_id=None,
    )


def user(evt_id: str, content: str, second: int, agent_id: str = ROOT) -> dict[str, Any]:
    return _event("user_message", evt_id, second, agent_id, content=content, attachments=[], context=[])


def step(
    evt_id: str, second: int, content: str = "", tools: tuple[str, ...] = (), agent_id: str = ROOT,
) -> dict[str, Any]:
    calls = [{"id": f"{evt_id}-{name}", "name": name, "arguments": {}} for name in tools]
    return _event("iteration", evt_id, second, agent_id, content=content or None, tool_calls=calls)


def tool(evt_id: str, name: str, content: str, second: int, call_id: str) -> dict[str, Any]:
    return _event("tool_result", evt_id, second, ROOT, tool_name=name, tool_call_id=call_id, content=content)


def notice(evt_id: str, text: str, second: int) -> dict[str, Any]:
    return _event("goal", evt_id, second, ROOT, content="", model_text=text)


def compaction(evt_id: str, summary: str, kept_from_id: str, kept_to_id: str, second: int) -> dict[str, Any]:
    return _event(
        "compaction", evt_id, second, ROOT, kept_from_id=kept_from_id, kept_to_id=kept_to_id,
        summary_text=summary, user_intent_summary=None,
    )


def completed(evt_id: str, second: int, agent_id: str = ROOT, name: str = "HELPER") -> dict[str, Any]:
    return _event("agent_completed", evt_id, second, agent_id, agent_name=name, status="success")


def seed(stores: Stores, *events: dict[str, Any]) -> list[dict[str, Any]]:
    """Write earlier turns to the conversation's events.jsonl, as the app leaves them."""
    folder = stores.files.conversation_dir(CONVERSATION)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    return list(events)
