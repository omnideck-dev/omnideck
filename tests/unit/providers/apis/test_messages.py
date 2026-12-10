"""Tests for Anthropic capability discovery and thinking request modes."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from providers import ChatResponse, MessagesApi, ModelInfo, ProviderClient, build_model_info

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


class _BedrockMessages:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def stream(
        self,
        *,
        model: str,
        messages: list[dict],
        max_tokens: int,
        thinking: dict | None = None,
        output_config: dict | None = None,
    ) -> _Stream:
        self.requests.append({
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "thinking": thinking,
            "output_config": output_config,
        })
        return _Stream()


def _client(messages: Any = None, listed: list[dict] = ()) -> SimpleNamespace:
    data = [SimpleNamespace(id=raw["id"], model_dump=lambda raw=raw: raw) for raw in listed]
    return SimpleNamespace(
        messages=messages or _Messages(),
        models=SimpleNamespace(list=AsyncMock(return_value=SimpleNamespace(data=data))),
    )


def _api(client: SimpleNamespace) -> MessagesApi:
    with patch("anthropic.AsyncAnthropic", return_value=client):
        return MessagesApi()


async def _request(
    model: str, options: dict, think: bool, model_info: ModelInfo | None = None,
) -> dict[str, Any]:
    client = _client()
    api = _api(client)
    await ProviderClient(api, {"anthropic_messages": api}).chat(
        model=model,
        messages=[{"role": "user", "content": "hello"}],
        options=options,
        think=think,
        model_info=model_info or build_model_info(model, "anthropic_messages", {}),
    )
    return client.messages.requests[-1]


async def test_request_kwargs_follow_installed_client_signature() -> None:
    """Bedrock SDK variants must not receive unsupported sampling fields."""
    client = _client(_BedrockMessages())

    await _api(client).chat(
        model="claude-opus-4-5",
        messages=[{"role": "user", "content": "hello"}],
        options={"temperature": 1, "top_k": 20, "top_p": 0.9, "num_predict": 4096},
        model_info=build_model_info("claude-opus-4-5", "anthropic_messages", {}),
    )

    [request] = client.messages.requests
    assert request["model"] == "claude-opus-4-5"
    assert request["max_tokens"] == 4096


async def test_request_kwargs_leave_flexible_wrappers_untouched() -> None:
    request = await _request("claude-opus-4-5", {"temperature": 0.5}, False)

    assert request["temperature"] == 0.5
    assert request["cache_control"] == {"type": "ephemeral"}


def _cached_usage() -> SimpleNamespace:
    return SimpleNamespace(
        input_tokens=2_000,
        output_tokens=300,
        cache_read_input_tokens=148_000,
        cache_creation_input_tokens=5_000,
    )


async def test_reply_counts_cached_tokens_in_the_prompt() -> None:
    api = _api(_client(_Messages(_cached_usage())))

    response = await api.chat(
        model="claude-opus-4-5",
        messages=[{"role": "user", "content": "hello"}],
        model_info=build_model_info("claude-opus-4-5", "anthropic_messages", {}),
    )

    assert response.usage.prompt_tokens == 155_000
    assert response.usage.completion_tokens == 300
    assert response.usage.cache_read_tokens == 148_000
    assert response.usage.cache_creation_tokens == 5_000


async def test_streamed_reply_counts_cached_tokens_in_the_prompt() -> None:
    events = [SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(type="text_delta", text="ok"))]
    api = _api(_client(_Messages(_cached_usage(), events)))

    chunks = [chunk async for chunk in api.chat_stream(
        model="claude-opus-4-5",
        messages=[{"role": "user", "content": "hello"}],
        model_info=build_model_info("claude-opus-4-5", "anthropic_messages", {}),
    )]

    [response] = [chunk for chunk in chunks if isinstance(chunk, ChatResponse)]
    assert response.usage.prompt_tokens == 155_000
    assert response.usage.completion_tokens == 300
    assert response.usage.cache_read_tokens == 148_000
    assert response.usage.cache_creation_tokens == 5_000


async def test_adaptive_thinking_uses_output_effort() -> None:
    request = await _request("claude-opus-5", {"reasoning_effort": "xhigh", "num_predict": 8192}, True)

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "xhigh"}
    assert "budget_tokens" not in request["thinking"]


async def test_a_small_max_output_raises_to_2048_and_thinks_with_half() -> None:
    request = await _request("claude-opus-4-5", {"thinking_budget": "extended", "num_predict": 512}, True)

    assert request["max_tokens"] == 2048
    assert request["thinking"] == {"type": "enabled", "budget_tokens": 1024}


async def test_thinking_budget_leaves_half_of_a_set_max_output_for_the_answer() -> None:
    request = await _request("claude-sonnet-4-5", {"thinking_budget": "standard", "num_predict": 8192}, True)

    assert request["max_tokens"] == 8192
    assert request["thinking"] == {"type": "enabled", "budget_tokens": 4096}


async def test_thinking_without_a_level_sends_the_model_default_effort() -> None:
    request = await _request("claude-haiku-5-5", {"num_predict": 8192}, True)

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "medium"}
    assert request["max_tokens"] == 8192


async def test_thinking_without_a_level_or_known_default_leaves_the_effort_to_anthropic() -> None:
    info = build_model_info("claude-new", "anthropic_messages", {
        "supports_thinking": True,
        "thinking_control": "reasoning_effort",
        "thinking_levels": ["low", "high"],
        "thinking_required": True,
    })

    request = await _request("claude-new", {}, False, info)

    assert request["thinking"] == {"type": "adaptive"}
    assert "output_config" not in request


async def test_thinking_does_not_force_a_temperature() -> None:
    request = await _request("claude-opus-5-5", {"reasoning_effort": "high"}, True)

    assert "temperature" not in request


@pytest.mark.parametrize(
    "model",
    ["claude-haiku-5-5", "claude-opus-5-5", "claude-sonnet-5", "claude-opus-4-8"],
)
async def test_models_that_reject_sampling_never_receive_it(model: str) -> None:
    options = {"temperature": 0.3, "top_p": 0.9, "top_k": 20}

    for think in (False, True):
        request = await _request(model, options, think)

        assert not {"temperature", "top_p", "top_k"} & request.keys()


async def test_older_models_drop_temperature_and_top_k_while_thinking() -> None:
    options = {"temperature": 0.3, "top_p": 0.97, "top_k": 20}

    thinking = await _request("claude-opus-4-5", options, True)
    plain = await _request("claude-opus-4-5", options, False)

    assert "temperature" not in thinking
    assert "top_k" not in thinking
    assert thinking["top_p"] == 0.97
    assert plain["temperature"] == 0.3
    assert plain["top_k"] == 20
    assert plain["top_p"] == 0.97


async def test_thinking_off_is_sent_to_claude_models_that_think_by_default() -> None:
    request = await _request("claude-haiku-5-5", {}, False)

    assert request["thinking"] == {"type": "disabled"}
    assert "output_config" not in request


@pytest.mark.parametrize(
    ("model", "effort"),
    [("claude-opus-5-5", "medium"), ("claude-sonnet-5-5", "high"), ("claude-fable-5-2", "high")],
)
async def test_claude_models_that_always_think_send_their_default_effort(model: str, effort: str) -> None:
    request = await _request(model, {}, False)

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": effort}


async def test_thinking_off_is_not_sent_to_models_with_a_token_budget() -> None:
    request = await _request("claude-sonnet-4-5", {}, False)

    assert "thinking" not in request


async def _listed_model(raw: dict) -> ModelInfo:
    [result] = await _api(_client(listed=[raw])).list_models()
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


async def test_model_list_marks_thinking_required_when_it_cannot_be_disabled() -> None:
    always = await _listed_model({
        "id": "claude-new-model",
        "capabilities": _adaptive_capabilities(disabled=False),
    })
    optional = await _listed_model({
        "id": "claude-other-model",
        "capabilities": _adaptive_capabilities(disabled=True),
    })

    assert always.thinking_required is True
    assert optional.thinking_required is False


async def test_model_list_uses_the_catalog_default_thinking_level() -> None:
    model = await _listed_model({
        "id": "claude-haiku-5-5",
        "capabilities": _adaptive_capabilities(disabled=True),
    })

    assert model.thinking_default == "medium"


async def test_model_list_uses_nested_anthropic_capabilities() -> None:
    model = await _listed_model({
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


async def test_requests_follow_the_listed_details_for_models_missing_from_the_catalog() -> None:
    info = await _listed_model({"id": "claude-new-model", "capabilities": _adaptive_capabilities(disabled=True)})

    thinking = await _request("claude-new-model", {}, True, info)
    off = await _request("claude-new-model", {}, False, info)

    assert thinking["thinking"] == {"type": "adaptive"}
    assert off["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize("model", ["claude-sonnet-4-5", "claude-haiku-4-5", "claude-opus-4-1"])
async def test_models_that_refuse_temperature_with_top_p_get_only_one(model: str) -> None:
    request = await _request(model, {"temperature": 0.3, "top_p": 0.9}, False)

    assert request["temperature"] == 0.3
    assert "top_p" not in request


async def test_empty_max_output_sends_the_model_maximum() -> None:
    request = await _request("claude-sonnet-4-5", {}, False)

    assert request["max_tokens"] == 64_000


async def test_empty_max_output_sends_the_maximum_the_provider_lists() -> None:
    info = build_model_info("claude-new-model", "anthropic_messages", {"max_output_tokens": 96_000})

    request = await _request("claude-new-model", {}, False, info)

    assert request["max_tokens"] == 96_000


async def test_empty_max_output_sends_16384_when_the_model_maximum_is_unknown() -> None:
    request = await _request("kimi-k3", {}, False)

    assert request["max_tokens"] == 16_384


async def test_typed_max_output_is_sent_unchanged() -> None:
    request = await _request("claude-sonnet-4-5", {"num_predict": 100_000}, False)

    assert request["max_tokens"] == 100_000


@pytest.mark.parametrize(
    ("level", "budget"),
    [("minimal", 1024), ("standard", 8192), ("extended", 32_000)],
)
async def test_thinking_budget_levels_keep_their_size_when_max_output_is_the_model_maximum(
    level: str, budget: int,
) -> None:
    request = await _request("claude-sonnet-4-5", {"thinking_budget": level}, True)

    assert request["max_tokens"] == 64_000
    assert request["thinking"] == {"type": "enabled", "budget_tokens": budget}


async def test_thinking_without_a_budget_level_uses_the_standard_budget() -> None:
    request = await _request("claude-sonnet-4-5", {}, True)

    assert request["thinking"] == {"type": "enabled", "budget_tokens": 8192}
