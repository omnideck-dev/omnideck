"""Tests for the application spawn tool.

Focused on input-validation paths that don't require a running LLM —
specifically the disabled-profile refusal.
"""

from contextlib import asynccontextmanager

import pytest

from agent_core import ExecutionResult
from tool_schemas import callable_to_json_schema
from agent_runtime import AgentRunRequest
from agents import AgentProfile
from tests.unit.agent_runtime.support import Stores, make_runner, make_runtime


class _Browser:
    @asynccontextmanager
    async def execution(self, **_kwargs):
        yield

    async def close(self):
        pass


async def _spawn(stores: Stores, profile: str) -> str:
    """Run a parent agent whose first action is a spawn_agent call and return the tool's answer."""
    answers: list[str] = []

    async def call(spawn_agent):
        answers.append(await spawn_agent(instructions="do something", agent_name="SUB", profile=profile))

    await _with_spawn_tool(stores, call)
    return answers[0]


async def _with_spawn_tool(stores: Stores, use) -> None:
    """Run a parent agent that hands its spawn_agent tool to ``use``."""
    stores.profiles.save(AgentProfile(id="parent", name="Parent", provider="ollama", model="m", allow_spawn=True))

    class _Executor:
        async def execute(self, **kwargs):
            context = kwargs["context"]
            with context.bind("PARENT", kwargs["capabilities"]):
                tools = {tool.__name__: tool for tool in kwargs["capabilities"].tools}
                await use(tools["spawn_agent"])
            return ExecutionResult("success")

    runner = make_runner(stores, browser_runtime=_Browser(), executor=_Executor)
    runtime = make_runtime(runner, stores)
    try:
        handle = await runtime.start(AgentRunRequest(
            conversation_id="conversation", message="test", attachments=None, profile_id="parent",
        ))
        await handle.wait()
    finally:
        await runtime.close()


@pytest.mark.unit
async def test_disabled_profile_returns_error_string(stores):
    """Disabled profile produces a clear error string, no LLM call."""
    stores.profiles.save(AgentProfile(id="off", name="Off", model="m", enabled=False))

    result = await _spawn(stores, "off")

    assert "disabled" in result
    assert "'off'" in result
    assert "list_agent_profiles" in result


@pytest.mark.unit
async def test_unknown_profile_returns_error_string(stores):
    """Unknown profile ID produces a clear error string, no LLM call."""
    result = await _spawn(stores, "ghost")

    assert "not found" in result
    assert "'ghost'" in result
    assert "list_agent_profiles" in result


@pytest.mark.unit
async def test_spawn_tool_schema_documents_every_argument(stores):
    """The model sees a described spawn_agent tool with the instructions and profile it must send."""
    schemas = []

    async def capture(spawn_agent):
        schemas.append(callable_to_json_schema(spawn_agent)["function"])

    await _with_spawn_tool(stores, capture)

    schema = schemas[0]
    assert schema["name"] == "spawn_agent"
    assert schema["description"]
    properties = schema["parameters"]["properties"]
    assert set(properties) == {"instructions", "profile", "agent_name"}
    assert all(properties[name]["description"] for name in properties)
    assert schema["parameters"]["required"] == ["instructions", "profile"]
