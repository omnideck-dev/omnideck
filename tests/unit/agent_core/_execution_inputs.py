"""Explicit executor inputs, event sinks, and a one-call tool runner for agent core tests."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from agent_core import (
    Agent,
    AgentCapabilities,
    AgentExecutor,
    ExecutionContext,
    get_active_agent_capabilities,
    get_execution_context,
)
from events import AgentEvent, ExecutionControl, get_current_agent_id
from llm import ChatMessage, ChatResponse, ToolCall, ToolCallFunction
from conversations import ConversationHistory
from providers import get_provider, reset_provider

TEST_AGENT_ID = "test-agent"
TEST_AGENT_NAME = "test-agent"


class RecordingSink:
    """An event sink that keeps every event it receives."""

    def __init__(self) -> None:
        self.events: list[AgentEvent] = []

    def add_event(self, event: AgentEvent) -> None:
        self.events.append(event)

    def subscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        pass

    def unsubscribe(self, handler: Callable[[AgentEvent], object]) -> None:
        pass

    def payloads(self, event_type: str) -> list[Any]:
        return [event.payload for event in self.events if event.payload.type == event_type]


class HistoryBridge(RecordingSink):
    """Forward published events into every history a test created without its own conversation id."""

    def __init__(self) -> None:
        super().__init__()
        self.histories: list[ConversationHistory] = []
        self.observers: list[Callable[[AgentEvent], object]] = []

    def add_event(self, event: AgentEvent) -> None:
        super().add_event(event)
        for observer in self.observers:
            observer(event)
        attributed = event.model_copy(update={"agent_id": TEST_AGENT_ID, "agent_name": TEST_AGENT_NAME, "depth": None})
        for history in self.histories:
            history.add_event(attributed)


class _TeeSink(RecordingSink):
    def __init__(self, *sinks: Any) -> None:
        super().__init__()
        self._sinks = sinks

    def add_event(self, event: AgentEvent) -> None:
        for sink in self._sinks:
            sink.add_event(event)


_bridges: list[HistoryBridge] = []


@contextmanager
def use_bridge(bridge: HistoryBridge) -> Iterator[HistoryBridge]:
    _bridges.append(bridge)
    try:
        yield bridge
    finally:
        _bridges.remove(bridge)


def make_context(
    sink: Any,
    *,
    execution_id: str = TEST_AGENT_ID,
    control: ExecutionControl | None = None,
    ancestors: tuple[tuple[str, str | None], ...] = (),
    parent_execution_id: str | None = None,
) -> ExecutionContext:
    return ExecutionContext(
        run_id="test", conversation_id="test", execution_id=execution_id,
        ancestors=ancestors, parent_execution_id=parent_execution_id,
        event_sink=sink, control=control or ExecutionControl(),
    )


@contextmanager
def bound_sink(
    sink: Any,
    *,
    capabilities: AgentCapabilities | None = None,
    control: ExecutionControl | None = None,
    name: str = TEST_AGENT_NAME,
) -> Iterator[ExecutionContext]:
    """Bind an event sink, capabilities, and control the way an execution owner does."""
    context = make_context(sink, control=control)
    with context.bind(name, capabilities or AgentCapabilities([])):
        yield context


def execution_inputs(provider, max_parallel_tools=1, *, capabilities: AgentCapabilities | None = None):
    outer = get_execution_context()
    bridge = _bridges[-1] if _bridges else RecordingSink()
    sink = _TeeSink(outer.event_sink, bridge) if outer is not None else bridge
    return dict(
        provider=provider,
        capabilities=capabilities if capabilities is not None else (get_active_agent_capabilities() or AgentCapabilities([])),
        max_parallel_tools=max_parallel_tools,
        context=make_context(
            sink,
            execution_id=get_current_agent_id() or TEST_AGENT_ID,
            ancestors=outer.ancestors if outer is not None else (),
            control=outer.control if outer is not None else None,
        ),
    )


class ScriptedProvider:
    """A provider that returns the given responses in order."""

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
    provider = ScriptedProvider([tool_call_response(name or tool.__name__, arguments), text_response("done")])
    agent = Agent(name="tool-runner", description="", instruction="", provider="test", model="test", options={})
    result = await AgentExecutor().execute(
        history=history, agent=agent, capabilities=AgentCapabilities([tool]), provider=provider,
        context=make_context(history, execution_id="tool-runner"),
    )
    result.raise_for_status()
    calls = recorder.payloads("tool_call")
    (tool_result,) = recorder.payloads("tool_result")
    return (calls[0] if calls else None), tool_result.content


def call_tool_sync(tool: Callable[..., Any], arguments: dict[str, Any], *, name: str | None = None) -> tuple[Any, str]:
    return asyncio.run(call_tool(tool, arguments, name=name))


def fake_provider() -> Any:
    """Return a fresh instance of the app's scripted fake provider, selected through MOCK_LLM."""
    name = "unit-test-fake"
    previous = os.environ.get("MOCK_LLM")
    os.environ["MOCK_LLM"] = "1"
    reset_provider(name)
    try:
        return get_provider(name)
    finally:
        reset_provider(name)
        if previous is None:
            os.environ.pop("MOCK_LLM", None)
        else:
            os.environ["MOCK_LLM"] = previous
