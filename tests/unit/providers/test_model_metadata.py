"""Tests for shared provider model metadata resolution."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from providers import (
    ChatCompletionsApi,
    ModelInfo,
    accepted_options,
    build_model_info,
    run_context_window,
)

pytestmark = pytest.mark.unit


def _thinking(model_id: str, request_format: str) -> ModelInfo:
    return build_model_info(model_id, request_format, {"supports_thinking": True})


def test_catalog_matches_provider_qualified_model_ids() -> None:
    model = _thinking("bedrock/openai.gpt-5.6-luna", "openai_responses")

    assert model.context_window == 1_050_000
    assert (model.thinking_levels or [])[-2:] == ["xhigh", "max"]


def test_gpt_56_controls_omit_unsupported_sampling_parameters() -> None:
    controls = _thinking("bedrock/openai.gpt-5.6-sol", "openai_responses").inference_controls or []

    assert "reasoning_effort" in controls
    assert "temperature" not in controls
    assert "top_p" not in controls


def test_request_guard_handles_provider_qualified_reasoning_models() -> None:
    model = build_model_info("bedrock/openai.gpt-5.6-sol", "openai_responses", {})

    assert accepted_options(model, {"temperature": 0.5, "top_p": 0.9}, think=False) == {}


def test_responses_reasoning_block_disables_sampling_for_unknown_models() -> None:
    reasoning = build_model_info("custom-reasoning-model", "openai_responses", {})
    chat = build_model_info("custom-chat-model", "openai_responses", {})

    assert accepted_options(reasoning, {"temperature": 0.5}, think=True) == {}
    assert accepted_options(chat, {"temperature": 0.5}, think=False) == {"temperature": 0.5}


async def test_discovered_values_take_precedence_even_when_false() -> None:
    raw = {
        "id": "gpt-5.6",
        "metadata": {
            "context_length": 42,
            "supports_images": False,
            "supported_parameters": ["reasoning_effort"],
        },
    }
    client = MagicMock()
    client.models.list = AsyncMock(return_value=SimpleNamespace(
        data=[SimpleNamespace(id=raw["id"], model_dump=lambda: raw)],
    ))
    with patch("openai.AsyncOpenAI", return_value=client):
        api = ChatCompletionsApi()

    [model] = await api.list_models()

    assert model.context_window == 42
    assert model.supports_images is False
    assert model.supports_thinking is True
    assert "temperature" not in (model.inference_controls or [])


def test_ollama_gpt_oss_uses_required_graded_thinking() -> None:
    model = _thinking("gpt-oss:20b", "ollama")

    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == ["low", "medium", "high"]
    assert model.thinking_required is True


@pytest.mark.parametrize("model_id", ["qwen3:8b", "kimi-k2.5:cloud", "kimi-k3:cloud"])
def test_ollama_thinking_without_catalog_levels_is_only_on_or_off(model_id: str) -> None:
    model = _thinking(model_id, "ollama")

    assert model.thinking_control is None
    assert model.thinking_levels is None
    assert model.thinking_default is None
    assert model.thinking_required is False
    assert "think" in (model.inference_controls or [])
    assert "reasoning_effort" not in (model.inference_controls or [])


def test_ollama_on_off_thinking_drops_a_saved_level() -> None:
    model = _thinking("qwen3:8b", "ollama")

    assert accepted_options(model, {"reasoning_effort": "max", "top_k": 40}, think=True) == {"top_k": 40}


@pytest.mark.parametrize(
    ("model_id", "efforts"),
    [
        ("gpt-6-sol", ["none", "low", "medium", "high", "xhigh", "max"]),
        ("gpt-6-luna", ["none", "low", "medium", "high", "xhigh", "max"]),
        ("gpt-6-astra", ["low", "medium", "high", "xhigh", "max"]),
        ("gpt-6.1-sol", ["low", "medium", "high", "xhigh", "max"]),
        ("gpt-6.1-terra", ["none", "low", "medium", "high", "xhigh", "max"]),
    ],
)
def test_gpt_6_models_use_their_documented_reasoning_levels(model_id: str, efforts: list[str]) -> None:
    model = _thinking(model_id, "openai_responses")

    assert model.context_window == 1_050_000
    assert model.max_output_tokens == 128_000
    assert model.supports_images is True
    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == efforts
    assert model.thinking_required is False


@pytest.mark.parametrize(
    ("model_id", "efforts", "default"),
    [
        ("gpt-5", ["minimal", "low", "medium", "high"], None),
        ("gpt-5-pro", ["high"], "high"),
        ("gpt-5-codex", ["low", "medium", "high"], None),
        ("gpt-5.1", ["none", "low", "medium", "high"], "none"),
        ("gpt-5.1-codex-max", ["low", "medium", "high"], None),
        ("gpt-5.2", ["none", "low", "medium", "high", "xhigh"], "none"),
        ("openai.gpt-5.2", ["none", "low", "medium", "high", "xhigh"], "none"),
        ("gpt-5.2-pro", ["medium", "high", "xhigh"], None),
        ("gpt-5.2-codex", ["low", "medium", "high", "xhigh"], None),
        ("gpt-5.3-codex", ["low", "medium", "high", "xhigh"], None),
        ("gpt-5.4-nano", ["none", "low", "medium", "high", "xhigh"], "none"),
        ("gpt-5.4-pro", ["medium", "high", "xhigh"], "medium"),
        ("gpt-5.5", ["none", "low", "medium", "high", "xhigh"], "medium"),
        ("gpt-5.5-pro", ["medium", "high", "xhigh"], "high"),
    ],
)
def test_gpt_5_models_use_their_documented_reasoning_levels(
    model_id: str, efforts: list[str], default: str | None,
) -> None:
    model = build_model_info(model_id, "openai_responses", {})

    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == efforts
    assert model.thinking_default == default


@pytest.mark.parametrize(
    ("model_id", "kept", "dropped"),
    [
        ("gpt-5.1", "none", "minimal"),
        ("gpt-5.2", "xhigh", "minimal"),
        ("gpt-5.3-codex", "xhigh", "none"),
    ],
)
def test_gpt_5_models_keep_their_own_levels_and_drop_others(model_id: str, kept: str, dropped: str) -> None:
    model = build_model_info(model_id, "openai_responses", {})

    assert accepted_options(model, {"reasoning_effort": kept}, think=True) == {"reasoning_effort": kept}
    assert accepted_options(model, {"reasoning_effort": dropped}, think=True) == {}


@pytest.mark.parametrize("model_id", ["gpt-5-chat-latest", "gpt-5.1-chat-latest", "gpt-5.2-chat-latest", "gpt-5.3-chat-latest"])
def test_gpt_5_chat_latest_models_do_not_think(model_id: str) -> None:
    model = build_model_info(model_id, "openai_responses", {})

    assert model.supports_thinking is False
    assert model.thinking_levels is None
    assert model.context_window == 128_000
    assert model.max_output_tokens == 16_384


@pytest.mark.parametrize(
    ("model", "request_format"),
    [
        ("claude-haiku-4-5", "anthropic_messages"),
        ("claude-new-model", "anthropic_messages"),
        ("anthropic/claude-sonnet-4-5", "openai_chat"),
        ("anthropic/claude-opus-5-5", "openai_chat"),
        ("us.anthropic.claude-sonnet-4-6", "openai_responses"),
    ],
)
def test_claude_models_offer_no_sampling_controls_in_any_format(model: str, request_format: str) -> None:
    sampling = ["temperature", "top_p", "top_k", "repetition_penalty"]
    listed = build_model_info(model, request_format, {"supported_parameters": [*sampling, "max_tokens"]})
    unlisted = build_model_info(model, request_format, {"supports_thinking": True})

    for info in (listed, unlisted):
        assert not {"temperature", "top_p", "top_k", "repeat_penalty"} & set(info.inference_controls or [])


def test_claude_haiku_55_uses_effort_levels_and_omits_sampling_controls() -> None:
    model = _thinking("claude-haiku-5-5", "anthropic_messages")
    controls = model.inference_controls or []

    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == ["low", "medium", "high", "xhigh", "max"]
    assert model.thinking_required is False
    assert model.thinking_default == "medium"
    assert "temperature" not in controls
    assert "top_p" not in controls
    assert "top_k" not in controls


def test_claude_opus_55_defaults_to_medium_effort_while_opus_5_stays_high() -> None:
    listed = {
        "supports_thinking": True,
        "thinking_control": "reasoning_effort",
        "thinking_levels": ["low", "medium", "high", "xhigh", "max"],
    }

    assert build_model_info("claude-opus-5-5", "anthropic_messages", listed).thinking_default == "medium"
    assert build_model_info("claude-opus-5", "anthropic_messages", listed).thinking_default == "high"


def test_kimi_k3_matches_bedrock_ids_and_defaults_to_max_reasoning() -> None:
    model = _thinking("us.moonshotai.kimi-k3", "openai_chat")
    unknown = build_model_info("moonshotai.kimi-k3.1-pro", "openai_chat", {})

    assert model.supports_images is True
    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == ["none", "low", "medium", "high", "xhigh", "max"]
    assert model.thinking_required is False
    assert model.thinking_default == "max"
    assert unknown.supports_images is False
    assert unknown.supports_thinking is False
    assert unknown.context_window is None


@pytest.mark.parametrize(
    ("model", "required"),
    [
        ("claude-opus-5-5", True),
        ("claude-sonnet-5-5", True),
        ("claude-fable-5-2", True),
        ("claude-mythos-5", True),
        ("claude-haiku-5-5", False),
        ("claude-opus-5", False),
        ("claude-sonnet-5", False),
    ],
)
def test_claude_models_that_cannot_turn_thinking_off_are_marked(model: str, required: bool) -> None:
    assert _thinking(model, "anthropic_messages").thinking_required is required


@pytest.mark.parametrize(
    ("model", "request_format", "when_unset", "default"),
    [
        ("claude-opus-5-5", "anthropic_messages", "default", "medium"),
        ("gpt-oss:20b", "ollama", "default", "medium"),
        ("us.moonshotai.kimi-k3", "openai_chat", "default", "max"),
        ("gpt-5.6", "openai_responses", "automatic", None),
        ("gpt-5.1", "openai_responses", "default", "none"),
        ("gpt-5.3-codex", "openai_responses", "automatic", None),
        ("claude-sonnet-4-5-20250929", "anthropic_messages", "off", "standard"),
        ("claude-haiku-5-5", "anthropic_messages", "off", "medium"),
        ("qwen3:8b", "ollama", "off", None),
    ],
)
def test_models_say_what_happens_when_no_thinking_level_is_sent(
    model: str, request_format: str, when_unset: str, default: str | None,
) -> None:
    info = _thinking(model, request_format)

    assert info.thinking_when_unset == when_unset
    assert info.thinking_default == default


def test_models_without_thinking_have_no_unset_thinking_behavior() -> None:
    assert build_model_info("llama3.2", "ollama", {}).thinking_when_unset is None


def test_a_listed_default_outside_the_levels_is_not_treated_as_known() -> None:
    model = build_model_info("custom-reasoning-model", "openai_responses", {
        "supports_thinking": True,
        "thinking_levels": ["low", "high"],
        "thinking_default": "medium",
    })

    assert model.thinking_when_unset == "automatic"
    assert model.thinking_default is None


def test_provider_listing_wins_over_the_catalog() -> None:
    model = build_model_info("claude-opus-5-5", "anthropic_messages", {
        "context_window": 200_000,
        "supports_thinking": True,
        "thinking_control": "reasoning_effort",
        "thinking_levels": ["low", "high"],
        "thinking_required": False,
        "thinking_default": "low",
    })

    assert model.context_window == 200_000
    assert model.thinking_levels == ["low", "high"]
    assert model.thinking_required is False
    assert model.thinking_default == "low"


def test_provider_thinking_control_sets_the_offered_controls() -> None:
    info = build_model_info("claude-opus-6", "anthropic_messages", {
        "supports_thinking": True,
        "thinking_control": "reasoning_effort",
        "thinking_levels": ["low", "medium", "high", "max"],
    })

    assert "reasoning_effort" in info.inference_controls
    assert "thinking_budget" not in info.inference_controls
    assert accepted_options(info, {"reasoning_effort": "high"}, think=True) == {
        "reasoning_effort": "high",
    }


def test_catalog_fills_only_what_the_provider_left_out() -> None:
    model = build_model_info("claude-opus-5-5", "anthropic_messages", {"context_window": 200_000})

    assert model.context_window == 200_000
    assert model.max_output_tokens == 128_000
    assert model.thinking_required is True
    assert model.thinking_default == "medium"


def test_provider_parameter_list_wins_over_catalog_unsupported_controls() -> None:
    listed = build_model_info("gpt-5.4", "openai_chat", {
        "supported_parameters": ["temperature", "max_tokens", "reasoning"],
    })
    unlisted = build_model_info("gpt-5.4", "openai_chat", {})

    assert "temperature" in (listed.inference_controls or [])
    assert "temperature" not in (unlisted.inference_controls or [])


def test_model_info_lists_fields_that_thinking_turns_off() -> None:
    claude = build_model_info("claude-opus-4-5", "anthropic_messages", {})
    gpt = build_model_info("custom-model", "openai_responses", {})
    local = build_model_info("qwen3:8b", "ollama", {})

    assert claude.thinking_excluded_controls == []
    assert gpt.thinking_excluded_controls == ["temperature", "top_p"]
    assert local.thinking_excluded_controls == []


def test_model_without_a_known_request_format_leaves_refusal_rules_unknown() -> None:
    model = ModelInfo(name="fake-model", request_format="ollama")

    assert model.thinking_excluded_controls is None
    assert accepted_options(model, {"temperature": 0.5, "top_p": 0.9}, think=True) == {
        "temperature": 0.5,
        "top_p": 0.9,
    }


def test_messages_models_default_to_their_output_maximum() -> None:
    model = build_model_info("claude-sonnet-4-5", "anthropic_messages", {})

    assert model.default_output_tokens == 64_000


def test_messages_models_with_an_unknown_maximum_default_to_16384() -> None:
    model = build_model_info("kimi-k3", "anthropic_messages", {})

    assert model.max_output_tokens is None
    assert model.default_output_tokens == 16_384


@pytest.mark.parametrize("request_format", ["openai_chat", "openai_responses", "ollama"])
def test_formats_where_the_provider_chooses_have_no_output_default(request_format: str) -> None:
    model = build_model_info("gpt-5.6-luna", request_format, {"max_output_tokens": 128_000})

    assert model.default_output_tokens is None


_THINKING_MODEL = ModelInfo(
    name="custom-model", request_format="openai_responses",
    supports_thinking=True,
    inference_controls=["temperature", "top_p", "num_predict", "think", "reasoning_effort"],
    thinking_excluded_controls=["temperature", "top_p"],
)


def test_accepted_options_keeps_everything_without_model_details() -> None:
    assert accepted_options(None, {"temperature": 0.2, "custom": 1, "top_p": None}, think=True) == {
        "temperature": 0.2,
        "custom": 1,
    }


def test_accepted_options_drops_options_the_model_does_not_accept() -> None:
    model = ModelInfo(name="m", request_format="ollama", inference_controls=["temperature", "num_predict"])

    assert accepted_options(model, {"temperature": 0.2, "top_k": 20, "num_ctx": 8192, "custom": 1}, think=False) == {
        "temperature": 0.2,
    }


def test_accepted_options_drops_options_refused_while_thinking() -> None:
    options = {"temperature": 0.2, "top_p": 0.9, "num_predict": 512}

    assert accepted_options(_THINKING_MODEL, options, think=True) == {"num_predict": 512}
    assert accepted_options(_THINKING_MODEL, options, think=False) == options


def test_accepted_options_drops_a_thinking_level_the_model_lacks() -> None:
    model = ModelInfo(
        name="m", request_format="ollama",
        inference_controls=["think", "reasoning_effort"],
        thinking_levels=["low", "medium", "high"],
    )

    assert accepted_options(model, {"reasoning_effort": "max"}, think=True) == {}
    assert accepted_options(model, {"reasoning_effort": "high"}, think=True) == {"reasoning_effort": "high"}


@pytest.mark.parametrize("api", ["ollama", "openai_responses", "openai_chat", "anthropic_messages"])
@pytest.mark.parametrize("is_cloud", [False, True])
def test_a_model_that_lists_no_context_size_lets_users_set_one(api: str, is_cloud: bool) -> None:
    info = build_model_info("some-model", api, {}, is_cloud=is_cloud)

    assert info.context_window is None
    assert "context_window" in (info.inference_controls or [])


def test_a_model_with_a_parameter_list_and_no_context_size_lets_users_set_one() -> None:
    info = build_model_info("some-model", "openai_chat", {"supported_parameters": ["temperature"]})

    assert "context_window" in (info.inference_controls or [])


@pytest.mark.parametrize(("api", "is_cloud", "configurable"), [
    ("ollama", False, True),
    ("ollama", True, False),
    ("openai_chat", False, False),
    ("anthropic_messages", False, False),
])
def test_only_local_ollama_models_that_list_a_size_let_users_set_it(
    api: str, is_cloud: bool, configurable: bool,
) -> None:
    info = build_model_info("some-model", api, {"context_window": 32_000}, is_cloud=is_cloud)

    assert ("context_window" in (info.inference_controls or [])) is configurable


def test_a_catalog_context_size_counts_as_listed() -> None:
    info = build_model_info("gpt-5.6", "openai_responses", {})

    assert info.context_window == 1_050_000
    assert "context_window" not in (info.inference_controls or [])


_OLLAMA_MODEL = ModelInfo(
    name="llama3.2:latest", request_format="ollama", context_window=131_072,
    inference_controls=["temperature", "context_window"],
)
_CLOUD_MODEL = ModelInfo(
    name="gpt-5.6-sol", request_format="openai_responses", context_window=1_050_000,
    inference_controls=["num_predict"],
)


@pytest.mark.parametrize(("model", "chosen", "expected"), [
    (_OLLAMA_MODEL, None, 131_072),
    (_OLLAMA_MODEL, 8192, 8192),
    (_CLOUD_MODEL, 8192, 1_050_000),
    (None, 8192, 8192),
    (None, None, None),
])
def test_run_context_window_uses_a_chosen_size_only_when_the_model_allows_it(
    model: ModelInfo | None, chosen: int | None, expected: int | None,
) -> None:
    assert run_context_window(model, chosen) == expected
