"""Tests for Anthropic capability discovery and thinking request modes."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from providers import ChatResponse, ModelInfo, ProviderClient

from tests.provider_clients import client_for

pytestmark = pytest.mark.unit


class _Stream:
    def __init__(self, usage: SimpleNamespace | None = None, events: list[SimpleNamespace] = ()) -> None:
        self._usage = usage or SimpleNamespace(input_tokens=1, output_tokens=1)
        self._events = list(events)

    async def __aenter__(self) -> "_Stream":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def __aiter__(self):
        for event in self._events:
            yield event

    async def get_final_message(self) -> SimpleNamespace:
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="ok")],
            usage=self._usage,
            stop_reason="end_turn",
        )


class _Messages:
    def __init__(self, usage: SimpleNamespace | None = None, events: list[SimpleNamespace] = ()) -> None:
        self.requests: list[dict[str, Any]] = []
        self._usage = usage
        self._events = events

    def stream(self, **kwargs: Any) -> _Stream:
        self.requests.append(kwargs)
        return _Stream(self._usage, self._events)


def _client(messages: Any = None, listed: list[dict] = ()) -> SimpleNamespace:
    data = [SimpleNamespace(id=raw["id"], model_dump=lambda raw=raw: raw) for raw in listed]
    return SimpleNamespace(
        messages=messages or _Messages(),
        models=SimpleNamespace(list=AsyncMock(return_value=SimpleNamespace(data=data))),
    )


def _provider(tmp_path: Path, client: SimpleNamespace) -> ProviderClient:
    with patch("anthropic.AsyncAnthropic", return_value=client):
        return client_for(tmp_path, "anthropic")


async def _request(
    tmp_path: Path, model: str, options: dict, think: bool, model_info: ModelInfo | None = None,
) -> dict[str, Any]:
    client = _client()
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hello"}],
        options=options,
        think=think,
        model_info=model_info,
    )
    return client.messages.requests[-1]


@pytest.mark.parametrize(
    "model",
    ["claude-haiku-4-5-20251001", "claude-sonnet-4-6", "claude-opus-5-5", "claude-new-model"],
)
@pytest.mark.parametrize("think", [False, True])
async def test_claude_requests_never_send_sampling(tmp_path: Path, model: str, think: bool) -> None:
    info = ModelInfo.from_listing(model, "anthropic_messages", {"supported_parameters": ["temperature", "top_p", "top_k"]})
    options = {"temperature": 0.2, "top_p": 0.9, "top_k": 20}

    for model_info in (info, ModelInfo.from_listing(model, "anthropic_messages", {})):
        request = await _request(tmp_path, model, options, think, model_info)

        assert not {"temperature", "top_p", "top_k", "extra_body"} & request.keys()
        assert request["cache_control"] == {"type": "ephemeral"}


def _cached_usage() -> SimpleNamespace:
    return SimpleNamespace(
        input_tokens=2_000,
        output_tokens=300,
        cache_read_input_tokens=148_000,
        cache_creation_input_tokens=5_000,
    )


async def test_reply_counts_cached_tokens_in_the_prompt(tmp_path: Path) -> None:
    provider = _provider(tmp_path, _client(_Messages(_cached_usage())))

    response = await provider.chat(
        model="claude-opus-4-5",
        messages=[{"role": "user", "content": "hello"}],
    )

    assert response.usage.prompt_tokens == 155_000
    assert response.usage.completion_tokens == 300
    assert response.usage.cache_read_tokens == 148_000
    assert response.usage.cache_creation_tokens == 5_000


async def test_streamed_reply_counts_cached_tokens_in_the_prompt(tmp_path: Path) -> None:
    events = [SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text="ok"))]
    provider = _provider(tmp_path, _client(_Messages(_cached_usage(), events)))

    chunks = [chunk async for chunk in provider.chat_stream(
        model="claude-opus-4-5",
        messages=[{"role": "user", "content": "hello"}],
    )]

    [response] = [chunk for chunk in chunks if isinstance(chunk, ChatResponse)]
    assert response.usage.prompt_tokens == 155_000
    assert response.usage.completion_tokens == 300
    assert response.usage.cache_read_tokens == 148_000
    assert response.usage.cache_creation_tokens == 5_000


async def test_adaptive_thinking_uses_output_effort(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-opus-5", {"reasoning_effort": "xhigh", "num_predict": 8192}, True)

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "xhigh"}
    assert "budget_tokens" not in request["thinking"]


async def test_a_small_max_output_raises_to_2048_and_thinks_with_half(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-opus-4-5", {"thinking_budget": "extended", "num_predict": 512}, True)

    assert request["max_tokens"] == 2048
    assert request["thinking"] == {"type": "enabled", "budget_tokens": 1024}


async def test_thinking_budget_leaves_half_of_a_set_max_output_for_the_answer(tmp_path: Path) -> None:
    request = await _request(
        tmp_path, "claude-sonnet-4-5", {"thinking_budget": "standard", "num_predict": 8192}, True,
    )

    assert request["max_tokens"] == 8192
    assert request["thinking"] == {"type": "enabled", "budget_tokens": 4096}


async def test_thinking_without_a_level_sends_the_model_default_effort(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-haiku-5-5", {"num_predict": 8192}, True)

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "medium"}
    assert request["max_tokens"] == 8192


async def test_thinking_without_a_level_or_known_default_leaves_the_effort_to_anthropic(tmp_path: Path) -> None:
    info = ModelInfo.from_listing("claude-new", "anthropic_messages", {
        "supports_thinking": True,
        "thinking_control": "reasoning_effort",
        "thinking_levels": ["low", "high"],
        "thinking_required": True,
    })

    request = await _request(tmp_path, "claude-new", {}, False, info)

    assert request["thinking"] == {"type": "adaptive"}
    assert "output_config" not in request


async def test_thinking_off_is_sent_to_claude_models_that_think_by_default(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-haiku-5-5", {}, False)

    assert request["thinking"] == {"type": "disabled"}
    assert "output_config" not in request


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("claude-opus-5-6", "medium"),
        ("claude-sonnet-5-6", "medium"),
        ("claude-opus-5-5", "medium"),
        ("claude-sonnet-5-5", "high"),
        ("claude-fable-5-2", "high"),
    ],
)
async def test_claude_models_that_always_think_send_their_default_effort(tmp_path: Path, model: str, effort: str) -> None:
    request = await _request(tmp_path, model, {}, False)

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": effort}


async def test_thinking_off_is_not_sent_to_models_with_a_token_budget(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-sonnet-4-5", {}, False)

    assert "thinking" not in request


async def _listed_model(tmp_path: Path, raw: dict) -> ModelInfo:
    [result] = await _provider(tmp_path, _client(listed=[raw])).list_models()
    return result


def _adaptive_capabilities(*, disabled: bool) -> dict:
    return {
        "thinking": {
            "supported": True,
            "types": {"adaptive": {"supported": True}, "disabled": {"supported": disabled}},
        },
        "effort": {
            "supported": True,
            **{level: {"supported": True} for level in ("low", "medium", "high", "xhigh", "max")},
        },
    }


async def test_model_list_marks_thinking_required_when_it_cannot_be_disabled(tmp_path: Path) -> None:
    always = await _listed_model(tmp_path, {
        "id": "claude-new-model",
        "capabilities": _adaptive_capabilities(disabled=False),
    })
    optional = await _listed_model(tmp_path, {
        "id": "claude-other-model",
        "capabilities": _adaptive_capabilities(disabled=True),
    })

    assert always.thinking_required is True
    assert optional.thinking_required is False


async def test_model_list_uses_the_catalog_default_thinking_level(tmp_path: Path) -> None:
    model = await _listed_model(tmp_path, {
        "id": "claude-haiku-5-5",
        "capabilities": _adaptive_capabilities(disabled=True),
    })

    assert model.thinking_default == "medium"


async def test_model_list_uses_nested_anthropic_capabilities(tmp_path: Path) -> None:
    model = await _listed_model(tmp_path, {
        "id": "claude-opus-5",
        "max_input_tokens": 1_000_000,
        "max_tokens": 128_000,
        "capabilities": {
            "image_input": {"supported": True},
            "thinking": {
                "supported": True,
                "types": {"adaptive": {"supported": True}},
            },
            "effort": {
                "supported": True,
                "low": {"supported": True},
                "medium": {"supported": True},
                "high": {"supported": True},
                "xhigh": {"supported": False},
                "max": {"supported": True},
            },
        },
    })

    assert model.context_window == 1_000_000
    assert model.max_output_tokens == 128_000
    assert model.supports_images is True
    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == ["low", "medium", "high", "max"]
    assert model.thinking_default == "high"
    assert "reasoning_effort" in (model.inference_controls or [])
    assert "thinking_budget" not in (model.inference_controls or [])


async def test_requests_follow_the_listed_details_for_models_missing_from_the_catalog(tmp_path: Path) -> None:
    info = await _listed_model(
        tmp_path, {"id": "claude-new-model", "capabilities": _adaptive_capabilities(disabled=True)},
    )

    thinking = await _request(tmp_path, "claude-new-model", {}, True, info)
    off = await _request(tmp_path, "claude-new-model", {}, False, info)

    assert thinking["thinking"] == {"type": "adaptive"}
    assert off["thinking"] == {"type": "disabled"}


async def test_empty_max_output_sends_the_model_maximum(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-sonnet-4-5", {}, False)

    assert request["max_tokens"] == 64_000


async def test_empty_max_output_sends_the_maximum_the_provider_lists(tmp_path: Path) -> None:
    info = ModelInfo.from_listing("claude-new-model", "anthropic_messages", {"max_output_tokens": 96_000})

    request = await _request(tmp_path, "claude-new-model", {}, False, info)

    assert request["max_tokens"] == 96_000


async def test_empty_max_output_sends_16384_when_the_model_maximum_is_unknown(tmp_path: Path) -> None:
    request = await _request(tmp_path, "kimi-k3", {}, False)

    assert request["max_tokens"] == 16_384


@pytest.mark.parametrize(("model", "chosen", "sent"), [
    ("claude-sonnet-4-5", 50_000, 50_000),
    ("claude-sonnet-4-5", 999_999, 64_000),
    ("claude-sonnet-4-5", -1, 64_000),
    ("kimi-k3", 999_999, 999_999),
])
async def test_chosen_max_output_is_sent_up_to_the_model_maximum(
    tmp_path: Path, model: str, chosen: int, sent: int,
) -> None:
    request = await _request(tmp_path, model, {"num_predict": chosen}, False)

    assert request["max_tokens"] == sent


@pytest.mark.parametrize(
    ("level", "budget"),
    [("minimal", 1024), ("standard", 8192), ("extended", 32_000)],
)
async def test_thinking_budget_levels_keep_their_size_when_max_output_is_the_model_maximum(
    tmp_path: Path, level: str, budget: int,
) -> None:
    request = await _request(tmp_path, "claude-sonnet-4-5", {"thinking_budget": level}, True)

    assert request["max_tokens"] == 64_000
    assert request["thinking"] == {"type": "enabled", "budget_tokens": budget}


async def test_thinking_without_a_budget_level_uses_the_standard_budget(tmp_path: Path) -> None:
    request = await _request(tmp_path, "claude-sonnet-4-5", {}, True)

    assert request["thinking"] == {"type": "enabled", "budget_tokens": 8192}
