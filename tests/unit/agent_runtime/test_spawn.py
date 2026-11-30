"""Tests for the application spawn tool.

Focused on input-validation paths that don't require a running LLM —
specifically the disabled-profile refusal.
"""


import pytest

from tool_schemas import callable_to_json_schema
from agent_runtime import AgentRunRequest
from agents import AgentProfile
from tests.e2e._protocol import say, spawn
from tests.recording_provider import RecordingProvider
from tests.unit.agent_runtime.support import Stores, make_factory, make_runner, make_runtime



async def _spawn(stores: Stores, profile: str) -> str:
    """Run a parent agent whose first action is a spawn_agent call and return the tool's answer."""
    events = await _run_parent(stores, spawn(say("do something"), profile, "SUB"), RecordingProvider())
    (answer,) = [event.payload.content for event in events if event.payload.type == "tool_result"]
    return answer


async def _run_parent(stores: Stores, message: str, provider: RecordingProvider) -> list:
    """Run a parent agent that is allowed to spawn sub agents."""
    stores.profiles.save(AgentProfile(id="parent", name="Parent", provider="ollama", model="m", allow_spawn=True))
    runner = make_runner(stores, factory=make_factory(stores, provider=provider))
    runtime = make_runtime(runner, stores)
    try:
        handle = await runtime.start(AgentRunRequest(
            conversation_id="conversation", message=message, attachments=None, profile_id="parent",
        ))
        await handle.wait()
        return [record.event async for record in handle.events()]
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
    provider = RecordingProvider()

    await _run_parent(stores, say("ok"), provider)

    schema = callable_to_json_schema(provider.calls[0].tools["spawn_agent"])["function"]
    assert schema["name"] == "spawn_agent"
    assert schema["description"]
    properties = schema["parameters"]["properties"]
    assert set(properties) == {"instructions", "profile", "agent_name"}
    assert all(properties[name]["description"] for name in properties)
    assert schema["parameters"]["required"] == ["instructions", "profile"]
