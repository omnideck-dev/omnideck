"""Tests for building agents from profiles."""

from typing import Any

import pytest

from agent_core import Agent
from agents import AgentProfile
from providers import ModelInfo, ProviderClient
from tests.provider_clients import ListsNoModels
from tests.unit.agent_runtime.support import Stores, make_factory


def _make_profile(**overrides) -> AgentProfile:
    defaults = {
        "id": "test",
        "name": "Test",
        "provider": "ollama",
        "model": "test-model:7b",
        "system_prompt": "You are a test agent.",
    }
    defaults.update(overrides)
    return AgentProfile(**defaults)


async def _no_spawn(instructions: str, profile: str) -> str:
    raise AssertionError("Building an agent must not spawn one")


async def _prepare(stores: Stores, profile: AgentProfile, **options: Any) -> Agent:
    prepared = await make_factory(stores).prepare(profile, spawn_agent=_no_spawn, **options)
    return prepared.agent


@pytest.mark.unit
async def test_basic_conversion(stores):
    """Profile fields flow through to the Agent."""
    p = _make_profile(temperature=0.5, top_k=40, think=True, context_window=16000)
    agent = await _prepare(stores, p)
    assert agent.name == "Test"
    assert agent.model == "test-model:7b"
    assert agent.think is True
    assert agent.instruction == "You are a test agent."
    assert agent.options == {"temperature": 0.5, "top_k": 40, "num_ctx": 16000}


@pytest.mark.unit
async def test_none_fields_omitted_from_options(stores):
    """Unset profile fields don't appear in the options dict."""
    p = _make_profile()
    agent = await _prepare(stores, p)
    assert agent.options == {}
    assert agent.think is False


@pytest.mark.unit
async def test_missing_model_raises(stores):
    """Profile with no model raises RuntimeError."""
    p = _make_profile(id="child", model="")
    with pytest.raises(RuntimeError, match="not fully configured"):
        await _prepare(stores, p)


@pytest.mark.unit
async def test_missing_provider_raises(stores):
    """Profile with no provider raises RuntimeError."""
    p = _make_profile(id="child", provider="")
    with pytest.raises(RuntimeError, match="not fully configured"):
        await _prepare(stores, p)


@pytest.mark.unit
async def test_name_override(stores):
    """Explicit name takes precedence over profile name."""
    p = _make_profile()
    agent = await _prepare(stores, p, name="CUSTOM")
    assert agent.name == "CUSTOM"


class _ListedModels(ListsNoModels):
    def __init__(self, *models: ModelInfo) -> None:
        self.models = list(models)

    async def list_models(self) -> list[ModelInfo]:
        return list(self.models)


@pytest.mark.unit
async def test_listed_cloud_model_sets_the_run_context(stores):
    profile = _make_profile(
        provider="aperture",
        model="bedrock/openai.gpt-5.6-sol",
        context_window=32_000,
        temperature=0.7,
        top_p=0.9,
        reasoning_effort="high",
        think=True,
    )
    client = _ListedModels(ModelInfo(
        name=profile.model, request_format="openai_responses",
        context_window=1_050_000,
        supports_thinking=True,
        inference_controls=[
            "think", "reasoning_effort",
            "num_predict", "max_iterations", "compaction_threshold",
        ],
        thinking_levels=["none", "low", "medium", "high", "xhigh", "max"],
    ))

    prepared = await make_factory(stores, client=ProviderClient(client, {})).prepare(profile, spawn_agent=_no_spawn)

    assert prepared.context_window == 1_050_000
    assert prepared.agent.think is True
    assert prepared.agent.model_info is not None
    assert prepared.agent.model_info.context_window == 1_050_000


@pytest.mark.unit
async def test_saved_claude_profile_with_sampling_still_loads(stores):
    stores.profiles.save(_make_profile(
        id="claude",
        provider="anthropic",
        model="claude-haiku-4-5-20251001",
        temperature=0.2,
        top_p=0.9,
        top_k=20,
        num_predict=4096,
    ))
    loaded = stores.profiles.get("claude")
    assert loaded is not None
    assert loaded.temperature == 0.2
    client = _ListedModels(ModelInfo.from_listing(loaded.model or "", "anthropic_messages", {}))

    prepared = await make_factory(stores, client=ProviderClient(client, {})).prepare(loaded, spawn_agent=_no_spawn)

    assert prepared.agent.model_info is not None


@pytest.mark.unit
async def test_listed_ollama_model_keeps_the_profile_context(stores):
    profile = _make_profile(context_window=16_000, temperature=0.7)
    client = _ListedModels(ModelInfo(
        name=profile.model, request_format="ollama",
        context_window=128_000,
        inference_controls=["temperature", "context_window"],
    ))

    prepared = await make_factory(stores, client=ProviderClient(client, {})).prepare(profile, spawn_agent=_no_spawn)

    assert prepared.context_window == 16_000
    assert prepared.agent.options == {"temperature": 0.7, "num_ctx": 16_000}


@pytest.mark.unit
async def test_listed_ollama_model_without_a_profile_context_uses_the_model_context(stores):
    profile = _make_profile(context_window=None)
    client = _ListedModels(ModelInfo(
        name=profile.model, request_format="ollama",
        context_window=131_072,
        inference_controls=["temperature", "context_window"],
    ))

    prepared = await make_factory(stores, client=ProviderClient(client, {})).prepare(profile, spawn_agent=_no_spawn)

    assert prepared.context_window == 131_072
    assert "num_ctx" not in prepared.agent.options


@pytest.mark.unit
async def test_unlisted_model_keeps_the_profile_context_and_options(stores):
    profile = _make_profile(context_window=16_000, temperature=0.7)

    prepared = await make_factory(stores, client=ProviderClient(_ListedModels(), {})).prepare(profile, spawn_agent=_no_spawn)

    assert prepared.context_window == 16_000
    assert prepared.agent.options == {"temperature": 0.7, "num_ctx": 16_000}
    assert prepared.agent.model_info is None


@pytest.mark.unit
@pytest.mark.parametrize("request_format", ["openai_chat", "openai_responses", "anthropic_messages", "ollama"])
async def test_listed_model_without_a_size_runs_with_the_saved_size(stores, request_format):
    profile = _make_profile(provider="openai_compat", model="served-model", context_window=32_768)
    client = _ListedModels(ModelInfo.from_listing(profile.model, request_format, {}))

    prepared = await make_factory(stores, client=ProviderClient(client, {})).prepare(profile, spawn_agent=_no_spawn)

    assert prepared.context_window == 32_768
