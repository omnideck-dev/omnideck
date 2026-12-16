"""Explicit executor inputs, event sinks, and a one-call tool runner for agent core tests."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from agent_core import (
    Agent,
    AgentCapabilities,
    AgentExecutor,
    ExecutionContext,
)
from events import ExecutionControl
from providers import ChatMessage, ChatResponse, ToolCall, ToolCallFunction
from conversations import ConversationHistory
from tests.fake_api import FakeApi
from tests.no_skills import no_skills
from tests.provider_clients import ListsNoModels, provider_client
from tests.recording_sink import RecordingSink

TEST_CONVERSATION_ID = "test"
TEST_AGENT_ID = "test-agent"
TEST_AGENT_NAME = "test-agent"


def _event(index: int, event_type: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": f"evt_test_{index}", "type": event_type, "timestamp": f"2026-01-01T00:00:{index:02d}",
        "conversation_id": TEST_CONVERSATION_ID, "agent_id": TEST_AGENT_ID, "agent_name": TEST_AGENT_NAME,
        "depth": 0, **fields,
    }


def make_history(*user_messages: str) -> ConversationHistory:
    """A root agent's history that already holds the given user messages."""
    history = ConversationHistory(conversation_id=TEST_CONVERSATION_ID)
    history.seed_events([
        _event(0, "agent_started", parent_agent_id=None),
        *(
            _event(index, "user_message", content=message, attachments=[])
            for index, message in enumerate(user_messages, start=1)
        ),
    ])
    return history


def make_context(
    sink: Any,
    *,
    execution_id: str = TEST_AGENT_ID,
    agent_name: str = TEST_AGENT_NAME,
    control: ExecutionControl | None = None,
    parent: ExecutionContext | None = None,
) -> ExecutionContext:
    return ExecutionContext(
        conversation_id=TEST_CONVERSATION_ID, execution_id=execution_id, agent_name=agent_name,
        parent=parent,
        event_sink=sink, control=control or ExecutionControl(asyncio.Event()),
    )


def execution_inputs(
    provider: Any,
    history: ConversationHistory,
    max_parallel_tools: int = 1,
    *,
    capabilities: AgentCapabilities,
) -> dict[str, Any]:
    """Executor arguments that read from ``history`` and publish into it, the way a run does."""
    return dict(
        client=provider_client(provider),
        history=history,
        capabilities=capabilities,
        max_parallel_tools=max_parallel_tools,
        context=make_context(history),
    )


class ScriptedApi(ListsNoModels):
    """A format API that returns the given responses in order."""

    def __init__(self, responses: list[ChatResponse]) -> None:
        self._responses = list(responses)
        self.requests: list[dict[str, Any]] = []

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.requests.append(kwargs)
        return self._responses.pop(0)

    async def chat_stream(self, **kwargs: Any):
        yield await self.chat(**kwargs)


def tool_call_response(name: str, arguments: dict[str, Any], *, call_id: str = "call_1") -> ChatResponse:
    return ChatResponse(
        message=ChatMessage(content=None, tool_calls=[ToolCall(id=call_id, function=ToolCallFunction(name=name, arguments=arguments))]),
        done_reason="tool_calls",
    )


def text_response(content: str) -> ChatResponse:
    return ChatResponse(message=ChatMessage(content=content), done_reason="stop")


async def call_tool(tool: Callable[..., Any], arguments: dict[str, Any], *, name: str | None = None) -> tuple[Any, str]:
    """Run one model-requested tool call through the executor.

    Returns the published tool call payload and the tool result text the model reads.
    """
    history = ConversationHistory(conversation_id="tool-call")
    recorder = RecordingSink()
    history.subscribe(recorder.add_event)
    provider = ScriptedApi([tool_call_response(name or tool.__name__, arguments), text_response("done")])
    agent = Agent(name="tool-runner", instruction="", provider="test", model="test", options={})
    result = await AgentExecutor().execute(
        hooks=[], max_parallel_tools=1, history=history, agent=agent, capabilities=AgentCapabilities([tool], skill_resolver=no_skills), client=provider_client(provider),
        context=make_context(history, execution_id="tool-runner", agent_name="tool-runner"),
    )
    result.raise_for_status()
    calls = recorder.payloads("tool_call")
    (tool_result,) = recorder.payloads("tool_result")
    return (calls[0] if calls else None), tool_result.content


def call_tool_sync(tool: Callable[..., Any], arguments: dict[str, Any], *, name: str | None = None) -> tuple[Any, str]:
    return asyncio.run(call_tool(tool, arguments, name=name))


def fake_api() -> Any:
    """Return a fresh instance of the app's scripted fake format API."""
    return FakeApi()
