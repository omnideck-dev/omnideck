"""Tests for Ollama response normalization, errors, and model listing."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from providers import ModelInfo, ProviderClient, ProviderError

from tests.provider_clients import client_for

pytestmark = pytest.mark.unit


@dataclass
class _FakeFunc:
    name: str
    arguments: dict[str, Any]


@dataclass
class _FakeToolCall:
    function: _FakeFunc


@dataclass
class _FakeMessage:
    content: str | None = None
    thinking: str | None = None
    tool_calls: list[_FakeToolCall] | None = None


@dataclass
class _FakeOllamaResponse:
    message: _FakeMessage = field(default_factory=_FakeMessage)
    prompt_eval_count: int = 0
    eval_count: int = 0
    done_reason: str | None = None
    done: bool = True
    total_duration: int = 0
    load_duration: int = 0
    prompt_eval_duration: int = 0
    eval_duration: int = 0


async def _async_iter(items):
    """Wrap items into an async iterator, mimicking Ollama's streaming response."""
    for item in items:
        yield item


def _provider(tmp_path: Path, client: AsyncMock) -> ProviderClient:
    with patch("ollama.AsyncClient", return_value=client):
        return client_for(tmp_path, "ollama")


async def _normalize_response(tmp_path: Path, raw: _FakeOllamaResponse):
    client = AsyncMock()
    client.chat.return_value = _async_iter([raw])
    return await _provider(tmp_path, client).chat(
        model="m", messages=[{"role": "user", "content": "hi"}],
    )


async def _wrap_ollama_error(tmp_path: Path, exc: Exception) -> ProviderError:
    client = AsyncMock()
    client.chat.side_effect = exc
    with pytest.raises(ProviderError) as caught:
        await _provider(tmp_path, client).chat(model="m", messages=[{"role": "user", "content": "hi"}])
    assert caught.value.__cause__ is exc
    return caught.value


@pytest.mark.asyncio
async def test_normalize_content_only(tmp_path: Path):
    raw = _FakeOllamaResponse(
        message=_FakeMessage(content="hello"),
        prompt_eval_count=100,
        eval_count=50,
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.content == "hello"
    assert result.message.thinking is None
    assert result.message.tool_calls is None
    assert result.usage.prompt_tokens == 100
    assert result.usage.completion_tokens == 50
    assert result.raw is raw


@pytest.mark.asyncio
async def test_normalize_thinking(tmp_path: Path):
    raw = _FakeOllamaResponse(
        message=_FakeMessage(content="answer", thinking="reasoning"),
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.thinking == "reasoning"


@pytest.mark.asyncio
async def test_normalize_tool_calls(tmp_path: Path):
    tc = _FakeToolCall(_FakeFunc(name="search", arguments={"q": "test"}))
    raw = _FakeOllamaResponse(
        message=_FakeMessage(tool_calls=[tc]),
    )
    result = await _normalize_response(tmp_path, raw)
    assert result.message.tool_calls is not None
    assert len(result.message.tool_calls) == 1
    assert result.message.tool_calls[0].function.name == "search"
    assert result.message.tool_calls[0].function.arguments == {"q": "test"}
    assert result.message.tool_calls[0].id is None


@pytest.mark.asyncio
async def test_normalize_done_reason(tmp_path: Path):
    raw = _FakeOllamaResponse(done_reason="stop")
    result = await _normalize_response(tmp_path, raw)
    assert result.done_reason == "stop"


@pytest.mark.asyncio
async def test_normalize_zero_token_counts(tmp_path: Path):
    raw = _FakeOllamaResponse(prompt_eval_count=0, eval_count=0)
    result = await _normalize_response(tmp_path, raw)
    assert result.usage.prompt_tokens == 0
    assert result.usage.completion_tokens == 0


@pytest.mark.asyncio
async def test_normalize_none_token_counts(tmp_path: Path):
    """Ollama may return None for token counts on empty responses."""
    raw = _FakeOllamaResponse()
    raw.prompt_eval_count = None  # type: ignore[assignment]
    raw.eval_count = None  # type: ignore[assignment]
    result = await _normalize_response(tmp_path, raw)
    assert result.usage.prompt_tokens == 0
    assert result.usage.completion_tokens == 0


@pytest.mark.asyncio
async def test_chat_delegates_to_client(tmp_path: Path):
    """Provider.chat calls the underlying AsyncClient.chat and normalizes."""
    chunk1 = _FakeOllamaResponse(message=_FakeMessage(content="response "))
    chunk2 = _FakeOllamaResponse(message=_FakeMessage(content="text"))
    final = _FakeOllamaResponse(
        message=_FakeMessage(content=""),
        prompt_eval_count=200,
        eval_count=80,
    )
    client = AsyncMock()
    client.chat.return_value = _async_iter([chunk1, chunk2, final])
    provider = _provider(tmp_path, client)

    result = await provider.chat(
        model="test-model",
        messages=[{"role": "user", "content": "hi"}],
    )

    client.chat.assert_called_once()
    call_kwargs = client.chat.call_args.kwargs
    assert call_kwargs["model"] == "test-model"
    assert call_kwargs["stream"] is True
    assert result.message.content == "response text"
    assert result.usage.prompt_tokens == 200


@pytest.mark.asyncio
async def test_wrap_response_error_400_not_retryable(tmp_path: Path):
    """Client errors like 400 should not be retried."""
    from ollama import ResponseError

    exc = ResponseError("does not support thinking", status_code=400)
    wrapped = await _wrap_ollama_error(tmp_path, exc)
    assert wrapped.retryable is False
    assert wrapped.status_code == 400


@pytest.mark.asyncio
async def test_wrap_response_error_500_retryable(tmp_path: Path):
    """Server errors like 500 should be retried."""
    from ollama import ResponseError

    exc = ResponseError("internal server error", status_code=500)
    wrapped = await _wrap_ollama_error(tmp_path, exc)
    assert wrapped.retryable is True
    assert wrapped.status_code == 500


@pytest.mark.asyncio
async def test_wrap_connection_error_retryable(tmp_path: Path):
    """Non-HTTP errors (connection issues) should be retried."""
    exc = ConnectionError("refused")
    wrapped = await _wrap_ollama_error(tmp_path, exc)
    assert wrapped.retryable is True
    assert wrapped.status_code is None


@pytest.mark.asyncio
async def test_list_models(tmp_path: Path):
    client = AsyncMock()
    provider = _provider(tmp_path, client)
    model1 = MagicMock()
    model1.model = "llama3:8b"
    model1.details = MagicMock(parameter_size="8B", quantization_level="Q4_K_M", family="llama")
    model2 = MagicMock()
    model2.model = "mistral:7b"
    model2.details = MagicMock(parameter_size="7B", quantization_level="Q4_0", family="mistral")
    model3 = MagicMock()
    model3.model = None
    client.list.return_value = MagicMock(models=[model1, model2, model3])

    show_resp = MagicMock()
    show_resp.capabilities = ["completion", "vision"]
    show_resp.modelinfo = {"llama.context_length": 131072}
    client.show = AsyncMock(return_value=show_resp)

    result = await provider.list_models()
    assert len(result) == 2
    assert result[0].name == "llama3:8b"
    assert result[0].context_window == 131072
    assert result[0].supports_images is True
    assert result[0].parameter_size == "8B"
    assert result[1].name == "mistral:7b"


async def _ollama_request(
    tmp_path: Path,
    options: dict[str, Any] | None,
    think: bool,
    model: str = "gpt-oss:20b",
    supports_thinking: bool = True,
) -> dict[str, Any]:
    client = AsyncMock()
    client.chat.return_value = _async_iter([_FakeOllamaResponse(message=_FakeMessage(content="ok"))])
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        options=options,
        think=think,
        model_info=ModelInfo.from_listing(model, "ollama", {"supports_thinking": supports_thinking}),
    )
    return client.chat.call_args.kwargs


@pytest.mark.asyncio
async def test_graded_thinking_uses_top_level_think_parameter(tmp_path: Path):
    kwargs = await _ollama_request(tmp_path, {"reasoning_effort": "high", "temperature": 0.2}, think=True)

    assert kwargs["think"] == "high"
    assert kwargs["options"] == {"temperature": 0.2}


@pytest.mark.asyncio
async def test_required_thinking_without_a_level_sends_the_default_level(tmp_path: Path):
    kwargs = await _ollama_request(tmp_path, None, think=False)

    assert kwargs["think"] == "medium"


@pytest.mark.asyncio
async def test_thinking_model_without_levels_sends_true_when_thinking_is_on(tmp_path: Path):
    kwargs = await _ollama_request(tmp_path, None, think=True, model="qwen3:8b")

    assert kwargs["think"] is True


@pytest.mark.asyncio
async def test_model_without_thinking_never_thinks(tmp_path: Path):
    kwargs = await _ollama_request(tmp_path, None, think=True, model="llama3.2", supports_thinking=False)

    assert kwargs["think"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["qwen3:8b", "kimi-k2.5:cloud"])
@pytest.mark.parametrize("level", ["low", "medium", "max"])
async def test_on_off_thinking_model_receives_true_instead_of_a_saved_level(tmp_path: Path, model: str, level: str):
    kwargs = await _ollama_request(tmp_path, {"reasoning_effort": level, "temperature": 0.2}, think=True, model=model)

    assert kwargs["think"] is True
    assert kwargs["options"] == {"temperature": 0.2}


@pytest.mark.asyncio
async def test_on_off_thinking_model_receives_false_when_thinking_is_off(tmp_path: Path):
    kwargs = await _ollama_request(tmp_path, {"reasoning_effort": "high"}, think=False, model="qwen3:8b")

    assert kwargs["think"] is False
    assert "options" not in kwargs


@pytest.mark.asyncio
async def test_thinking_model_without_catalog_levels_lists_no_levels(tmp_path: Path):
    client = AsyncMock()
    client.list.return_value = MagicMock(models=[MagicMock(model="qwen3:8b", details=None)])
    client.show.return_value = MagicMock(
        capabilities=["completion", "tools", "thinking"],
        modelinfo={"qwen3.context_length": 40960},
    )

    result = await _provider(tmp_path, client).list_models()

    assert result[0].supports_thinking is True
    assert result[0].thinking_control is None
    assert result[0].thinking_levels is None
    assert result[0].thinking_default is None
    assert "think" in (result[0].inference_controls or [])
    assert "reasoning_effort" not in (result[0].inference_controls or [])


@pytest.mark.asyncio
async def test_gpt_oss_exposes_required_thinking_levels(tmp_path: Path):
    client = AsyncMock()
    client.list.return_value = MagicMock(models=[MagicMock(model="gpt-oss:20b", details=None)])
    client.show.return_value = MagicMock(
        capabilities=["completion", "thinking"],
        modelinfo={"gptoss.context_length": 131072},
    )

    result = await _provider(tmp_path, client).list_models()

    assert result[0].thinking_control == "reasoning_effort"
    assert result[0].thinking_levels == ["low", "medium", "high"]
    assert result[0].thinking_required is True
    assert "reasoning_effort" in (result[0].inference_controls or [])


async def _context_request(tmp_path: Path, model: str, options: dict[str, Any] | None) -> dict[str, Any]:
    client = AsyncMock()
    client.chat.return_value = _async_iter([_FakeOllamaResponse(message=_FakeMessage(content="ok"))])
    await _provider(tmp_path, client).chat(
        model=model,
        messages=[{"role": "user", "content": "hi"}],
        options=options,
        model_info=ModelInfo.from_listing(
            model, "ollama", {"context_window": 131_072}, is_cloud=model.endswith(":cloud"),
        ),
    )
    return client.chat.call_args.kwargs


@pytest.mark.asyncio
async def test_empty_context_size_sends_the_model_context_window(tmp_path: Path):
    kwargs = await _context_request(tmp_path, "llama3.2:latest", None)

    assert kwargs["options"] == {"num_ctx": 131_072}


@pytest.mark.asyncio
async def test_chosen_context_size_is_sent(tmp_path: Path):
    kwargs = await _context_request(tmp_path, "llama3.2:latest", {"num_ctx": 8192})

    assert kwargs["options"] == {"num_ctx": 8192}


@pytest.mark.asyncio
async def test_cloud_model_gets_no_context_size(tmp_path: Path):
    kwargs = await _context_request(tmp_path, "kimi-k2.5:cloud", {"num_ctx": 8192})

    assert "options" not in kwargs


@pytest.mark.asyncio
async def test_listed_cloud_models_hide_the_context_size_setting(tmp_path: Path):
    names = ["kimi-k2.5:cloud", "gemma4:31b-cloud", "deepseek-v4.1-flash:1017-cloud", "qwen3:8b"]
    client = AsyncMock()
    client.list.return_value = MagicMock(models=[MagicMock(model=name, details=None) for name in names])
    client.show.return_value = MagicMock(capabilities=["completion"], modelinfo={"llama.context_length": 262_144})

    result = {model.name: model for model in await _provider(tmp_path, client).list_models()}

    assert [result[name].is_cloud for name in names] == [True, True, True, False]
    assert [
        "context_window" in (result[name].inference_controls or []) for name in names
    ] == [False, False, False, True]


@pytest.mark.asyncio
@pytest.mark.parametrize(("listed", "chosen", "sent"), [
    ({"max_output_tokens": 4096}, 999_999, 4096),
    ({"max_output_tokens": 4096}, -1, -1),
    ({}, 999_999, 999_999),
    ({}, -1, -1),
])
async def test_chosen_max_output_is_sent_up_to_the_model_maximum(
    tmp_path: Path, listed: dict[str, Any], chosen: int, sent: int,
):
    client = AsyncMock()
    client.chat.return_value = _async_iter([_FakeOllamaResponse(message=_FakeMessage(content="ok"))])
    await _provider(tmp_path, client).chat(
        model="llama3.2",
        messages=[{"role": "user", "content": "hi"}],
        options={"num_predict": chosen},
        model_info=ModelInfo.from_listing("llama3.2", "ollama", listed),
    )

    assert client.chat.call_args.kwargs["options"] == {"num_predict": sent}
