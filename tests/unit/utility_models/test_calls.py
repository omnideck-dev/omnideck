"""Tests for preparing utility-model calls."""

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from providers import ModelInfo, ProviderClient
from settings import SettingsFile
from utility_models import configured_model, prepare_utility_call

from tests.provider_clients import listing_client

pytestmark = pytest.mark.unit




def _settings(tmp_path: Path, values: dict[str, Any]) -> SettingsFile:
    settings = SettingsFile(tmp_path)
    settings.save(values)
    return settings


async def _prepare(tmp_path: Path, utility: str, values: dict[str, Any], client: ProviderClient):
    get_client = MagicMock(return_value=client)
    call = await prepare_utility_call(utility, _settings(tmp_path, values), get_client)  # type: ignore[arg-type]
    return call, get_client


async def test_vision_uses_native_sampling_and_model_bounded_cap(tmp_path):
    client = listing_client(ModelInfo(
        name="openai.gpt-5.6-luna", request_format="openai_responses",
        max_output_tokens=128_000,
        inference_controls=["temperature", "top_p", "num_predict"],
    ))

    call, get_client = await _prepare(tmp_path, "vision", {
        "vision_provider": "aperture",
        "vision_model": "openai.gpt-5.6-luna",
        "vision_options": {"top_k": 20, "num_ctx": 60_000},
    }, client)

    get_client.assert_called_once_with("aperture")
    assert call is not None
    assert call.client is client
    assert call.model_info is not None
    assert "temperature" not in call.options
    assert call.options["num_predict"] == 2048


async def test_cap_never_exceeds_selected_model_output_limit(tmp_path):
    client = listing_client(ModelInfo(name="tiny", request_format="ollama", max_output_tokens=32, inference_controls=["num_predict"]))

    call, _ = await _prepare(tmp_path, "title", {"title_provider": "ollama", "title_model": "tiny"}, client)

    assert call is not None
    assert call.options == {"num_predict": 32}


async def test_explicit_compatible_override_is_preserved(tmp_path):
    client = listing_client(ModelInfo(
        name="claude", request_format="anthropic_messages",
        max_output_tokens=16_384,
        inference_controls=["temperature", "top_k", "top_p", "num_predict"],
    ))

    call, _ = await _prepare(tmp_path, "compaction", {
        "compaction_provider": "anthropic",
        "compaction_model": "claude",
        "compaction_options": {"temperature": 0.1, "top_k": 10, "num_predict": 2048},
    }, client)

    assert call is not None
    assert call.options == {"temperature": 0.1, "top_k": 10, "num_predict": 2048}


async def test_explicit_output_override_is_bounded_by_model_limit(tmp_path):
    client = listing_client(ModelInfo(name="small-output-model", request_format="ollama", max_output_tokens=1024, inference_controls=["num_predict"]))

    call, _ = await _prepare(tmp_path, "compaction", {
        "compaction_provider": "ollama",
        "compaction_model": "small-output-model",
        "compaction_options": {"num_predict": 4096},
    }, client)

    assert call is not None
    assert call.options == {"num_predict": 1024}


async def test_thinking_leaves_output_to_the_model(tmp_path):
    client = listing_client(ModelInfo(
        name="claude-sonnet-4-5", request_format="anthropic_messages",
        supports_thinking=True,
        inference_controls=["temperature", "top_k", "top_p", "num_predict", "think"],
        thinking_excluded_controls=["temperature", "top_k", "top_p"],
    ))

    call, _ = await _prepare(tmp_path, "vision", {
        "vision_provider": "anthropic",
        "vision_model": "claude-sonnet-4-5",
        "vision_options": {"temperature": 0.3, "top_k": 20, "top_p": 0.9},
        "vision_think": True,
    }, client)

    assert call is not None
    assert call.think is True
    assert "num_predict" not in call.options


async def test_compaction_thinks_at_the_chosen_level(tmp_path):
    client = listing_client(ModelInfo(
        name="gpt-5.6", request_format="openai_responses",
        supports_thinking=True,
        inference_controls=["num_predict", "think", "reasoning_effort"],
        thinking_control="reasoning_effort",
        thinking_levels=["low", "medium", "high"],
    ))

    call, _ = await _prepare(tmp_path, "compaction", {
        "compaction_provider": "openai",
        "compaction_model": "gpt-5.6",
        "compaction_think": True,
        "compaction_options": {"reasoning_effort": "high"},
    }, client)

    assert call is not None
    assert call.think is True
    assert call.options == {"reasoning_effort": "high"}


async def test_unknown_model_keeps_the_settings_and_the_cap(tmp_path):
    call, _ = await _prepare(tmp_path, "vision", {
        "vision_provider": "ollama",
        "vision_model": "missing",
        "vision_options": {"temperature": 0.2},
        "vision_think": True,
    }, listing_client())

    assert call is not None
    assert call.model_info is None
    assert call.think is True
    assert call.options == {"temperature": 0.2, "num_predict": 2048}


async def test_title_uses_its_set_max_output(tmp_path):
    client = listing_client(ModelInfo(name="m", request_format="ollama", inference_controls=["num_predict"]))

    call, _ = await _prepare(tmp_path, "title", {
        "title_provider": "ollama", "title_model": "m", "title_options": {"num_predict": 400},
    }, client)

    assert call is not None
    assert call.options == {"num_predict": 400}


async def test_title_thinks_at_its_set_level(tmp_path):
    client = listing_client(ModelInfo.from_listing("gpt-5.6", "openai_responses", {}))

    call, _ = await _prepare(tmp_path, "title", {
        "title_provider": "openai", "title_model": "gpt-5.6",
        "title_think": True, "title_options": {"reasoning_effort": "medium"},
    }, client)

    assert call is not None
    assert call.think is True
    assert call.options == {"reasoning_effort": "medium"}


@pytest.mark.parametrize(("model", "think", "options"), [
    ("gpt-5.1", False, {"num_predict": 50}),
    ("gpt-5.2", False, {"num_predict": 50}),
    ("gpt-5.3-codex", True, {"reasoning_effort": "low"}),
])
async def test_title_forces_the_lowest_level_only_when_the_model_would_think(tmp_path, model, think, options):
    client = listing_client(ModelInfo.from_listing(model, "openai_responses", {}))

    call, _ = await _prepare(tmp_path, "title", {"title_provider": "openai", "title_model": model}, client)

    assert call is not None
    assert call.think is think
    assert call.options == options


async def test_vision_leaves_output_to_a_model_that_thinks_when_no_level_is_sent(tmp_path):
    client = listing_client(ModelInfo.from_listing("gpt-5-mini", "openai_responses", {}))

    call, _ = await _prepare(tmp_path, "vision", {"vision_provider": "openai", "vision_model": "gpt-5-mini"}, client)

    assert call is not None
    assert call.think is False
    assert call.options == {}


async def test_vision_caps_a_model_whose_level_turns_thinking_off(tmp_path):
    client = listing_client(ModelInfo.from_listing("gpt-5.6", "openai_responses", {}))

    call, _ = await _prepare(tmp_path, "vision", {
        "vision_provider": "openai", "vision_model": "gpt-5.6",
        "vision_think": True, "vision_options": {"reasoning_effort": "none"},
    }, client)

    assert call is not None
    assert call.options == {"reasoning_effort": "none", "num_predict": 2048}


async def test_compaction_keeps_a_set_max_output_while_thinking(tmp_path):
    client = listing_client(ModelInfo.from_listing("claude-sonnet-4-5", "anthropic_messages", {}))

    call, _ = await _prepare(tmp_path, "compaction", {
        "compaction_provider": "anthropic", "compaction_model": "claude-sonnet-4-5",
        "compaction_think": True, "compaction_options": {"thinking_budget": "standard", "num_predict": 16_000},
    }, client)

    assert call is not None
    assert call.options == {"thinking_budget": "standard", "num_predict": 16_000}


@pytest.mark.parametrize("settings", [
    {"vision_provider": "", "vision_model": "m"},
    {"vision_provider": "ollama", "vision_model": ""},
])
async def test_unset_provider_or_model_means_no_call(tmp_path, settings):
    call, get_client = await _prepare(tmp_path, "vision", settings, listing_client())

    assert call is None
    get_client.assert_not_called()
    assert configured_model("vision", _settings(tmp_path, settings)) is None
