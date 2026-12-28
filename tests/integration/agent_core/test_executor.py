"""Exercise the public agent core directly with the real FakeApi protocol."""

import asyncio
from copy import deepcopy

import pytest

from agent_core import AgentExecutor, ExecutionContext, get_execution_context
from events import ExecutionControl
from agent_core import Agent
from agent_core import AgentCapabilities
from conversations import ConversationHistory
from events import AgentEvent, AgentStartedPayload, UserMessagePayload
from tool_schemas import Skill
from tests.fake_api import FakeApi
from tests.no_skills import no_skills
from tests.provider_clients import ListsNoModels, provider_client
from tests.e2e._protocol import call_tool, say


def fake_api():
    """Return a fresh instance of the app's scripted fake provider."""
    return FakeApi()


class RecordingApi(ListsNoModels):
    """Record requests at the model boundary, retaining the fake provider's behavior."""

    def __init__(self):
        self.requests = []
        self._fake = fake_api()

    async def chat_stream(self, **kwargs):
        self.requests.append(
            {
                **deepcopy(kwargs),
                "tools": [tool.__name__ for tool in (kwargs.get("tools") or [])],
            }
        )
        async for chunk in self._fake.chat_stream(**kwargs):
            yield chunk


def prepare(prompt, capabilities=None, *, identity="standalone"):
    agent = Agent(name=identity, instruction="system", provider="fake", model="fake-model", options={})
    capabilities = capabilities or AgentCapabilities([], skill_resolver=no_skills)
    history = ConversationHistory(conversation_id=identity, agent_id=identity)
    history.set_system_message(agent.instruction)
    context = ExecutionContext(
        execution_id=identity,
        agent_name=agent.name,
        conversation_id=identity,
        event_sink=history,
        control=ExecutionControl(asyncio.Event()),
    )
    # A caller supplies accepted input and lifecycle; the executor owns only
    # model/tool iterations. These are input events, not fabricated responses.
    context.publish(
        AgentEvent(
            payload=AgentStartedPayload(
                type="agent_started",
                agent_id=identity,
                agent_name=identity,
            )
        )
    )
    context.publish(AgentEvent(payload=UserMessagePayload(type="user_message", content=prompt)))
    return dict(agent=agent, capabilities=capabilities, history=history, context=context)


async def test_standalone_executor_loads_tools_and_guidance_for_next_request():
    calls = []

    async def echo(value: str) -> str:
        """Echo a value."""
        calls.append(value)
        return value

    async def enable_skill() -> str:
        """Enable echo and its guidance for subsequent model calls."""
        capabilities.load(
            Skill(id="echo", name="Echo", description="Echo values", prompt="Echo guidance", tools=[echo])
        )
        return "enabled"

    capabilities = AgentCapabilities([enable_skill], skill_resolver=no_skills)
    inputs = prepare(call_tool("enable_skill") + call_tool("echo", value="verified") + say("done"), capabilities)
    provider = RecordingApi()
    result = await AgentExecutor().execute(hooks=[], max_parallel_tools=1, **inputs, client=provider_client(provider))

    assert result.status == "success"
    assert result.output == "done"
    assert calls == ["verified"]
    assert "echo" not in provider.requests[0]["tools"]
    assert "echo" in provider.requests[1]["tools"]
    assert "Echo guidance" in provider.requests[1]["messages"][0]["content"]
    assert inputs["capabilities"].loaded_skill_ids == {"echo"}


async def test_same_executor_keeps_concurrent_capabilities_control_and_events_isolated():
    executor = AgentExecutor()
    reached = asyncio.Event()
    release = asyncio.Event()

    async def pause() -> str:
        """Wait for the other execution to finish."""
        reached.set()
        await release.wait()
        return "released"

    first = prepare(call_tool("pause") + say("first"), AgentCapabilities([pause], skill_resolver=no_skills), identity="first")
    second = prepare(say("second"), identity="second")
    first_provider, second_provider = RecordingApi(), RecordingApi()
    first_task = asyncio.create_task(executor.execute(hooks=[], max_parallel_tools=1, **first, client=provider_client(first_provider)))
    try:
        await asyncio.wait_for(reached.wait(), 5)
        first["context"].control.stop()
        other = await executor.execute(hooks=[], max_parallel_tools=1, **second, client=provider_client(second_provider))
    finally:
        release.set()
    stopped = await asyncio.wait_for(first_task, 5)

    assert stopped.status == "stopped"
    assert other.status == "success" and other.output == "second"
    assert second_provider.requests[0]["tools"] == []
    assert all("first" not in str(m) for m in second_provider.requests[0]["messages"])
    assert not second["context"].control.stop_event.is_set()


async def test_nudge_uses_supplied_inbox_and_is_consumed_once():
    inputs = prepare(say("original"))
    inputs["context"].control.nudge(say("nudged"))
    provider = RecordingApi()
    result = await AgentExecutor().execute(hooks=[], max_parallel_tools=1, **inputs, client=provider_client(provider))
    assert result.status == "success" and result.output == "nudged"
    assert inputs["context"].control.drain_nudges() == []
    assert any("nudged" in m.get("content", "") for m in provider.requests[0]["messages"])


async def test_stop_before_execution_makes_no_provider_request():
    inputs = prepare(say("never"))
    inputs["context"].control.stop()
    provider = RecordingApi()
    result = await AgentExecutor().execute(hooks=[], max_parallel_tools=1, **inputs, client=provider_client(provider))
    assert result.status == "stopped" and result.output is None
    assert provider.requests == []


async def test_provider_failure_returns_partial_output_and_typed_error():
    inputs = prepare("<<PROVIDERFAIL mid>>quota exhausted<<END>>")
    provider = RecordingApi()
    result = await AgentExecutor().execute(hooks=[], max_parallel_tools=1, **inputs, client=provider_client(provider))
    assert result.status == "error"
    assert result.error and "quota exhausted" in result.error
    assert result.output
    assert any(m.get("role") == "assistant" and m.get("content") == result.output for m in inputs["history"].messages)


async def test_cancellation_restores_the_bound_execution():
    reached = asyncio.Event()

    async def pause() -> str:
        """Block until cancelled by the caller."""
        reached.set()
        await asyncio.Event().wait()
        return "unreachable"

    inputs = prepare(call_tool("pause"), AgentCapabilities([pause], skill_resolver=no_skills))

    async def execute_and_verify_cleanup():
        try:
            return await AgentExecutor().execute(hooks=[], max_parallel_tools=1, **inputs, client=provider_client(fake_api()))
        finally:
            assert get_execution_context() is None

    task = asyncio.create_task(execute_and_verify_cleanup())
    await asyncio.wait_for(reached.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert get_execution_context() is None
