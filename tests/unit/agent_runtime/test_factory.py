"""Tests for building agents from profiles."""

from typing import Any

import pytest

from agent_core import Agent
from agents import AgentProfile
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
