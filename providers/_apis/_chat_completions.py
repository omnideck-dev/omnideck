"""The OpenAI Chat Completions request format, also served by compatible servers."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

from tool_schemas import callable_to_json_schema

if TYPE_CHECKING:
    from openai.types import CompletionUsage, Model
    from openai.types.chat import ChatCompletion

from .._model_metadata import (
    build_model_info,
    discovered_metadata,
    request_sampling,
)
from .._types import (
    ChatDelta,
    ChatMessage,
    ChatResponse,
    ModelInfo,
    ProviderError,
    TokenUsage,
    ToolCall,
    ToolCallFunction,
)

logger = logging.getLogger(__name__)

_MODEL_CACHE_TTL = 300.0  # 5 minutes

# Finish reason → normalized done_reason
_DONE_REASON_MAP: dict[str, str] = {
    "stop": "stop",
    "length": "length",
    "tool_calls": "tool_calls",
    "content_filter": "stop",
}

_RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

_EXTRA_BODY_SAMPLING = {"top_k": "top_k", "repeat_penalty": "repetition_penalty"}


class ChatCompletionsApi:
    """Sends requests in the OpenAI Chat Completions format."""


    def __init__(
        self,
        base_url: str | None = None,
        *,
        proxy_socket: Path | None = None,
        send_authorization: bool = True,
    ) -> None:
        self._model_cache: list[ModelInfo] | None = None
        self._model_cache_at: float = 0.0
        self._completion_token_models: set[str] = set()
        # Lazy import — the openai package is an optional heavy dep.
        import openai

        if proxy_socket is not None:
            # Route all SDK traffic through the llm_proxy broker's UDS.
            # The broker injects the real API key; we pass a placeholder so
            # the SDK doesn't complain about a missing key.
            import httpx

            transport = httpx.AsyncHTTPTransport(uds=str(proxy_socket))
            http_client = httpx.AsyncClient(transport=transport)
            self._client = openai.AsyncOpenAI(
                http_client=http_client,
                base_url="http://localhost/v1",
                api_key="proxy",
            )
        else:
            kwargs: dict[str, Any] = {}
            if base_url:
                kwargs["base_url"] = base_url
            # Many OpenAI-compatible servers require a non-empty api_key even when
            # auth is disabled; use a placeholder so the SDK doesn't complain.
            kwargs["api_key"] = "not-required"
            client_class = openai.AsyncOpenAI
            if not send_authorization:

                class _NoAuthAsyncOpenAI(openai.AsyncOpenAI):
                    @property
                    @override
                    def auth_headers(self) -> dict[str, str]:
                        return {}

                client_class = _NoAuthAsyncOpenAI
            self._client = client_class(**kwargs)


    def _build_kwargs(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None,
        options: dict[str, Any] | None,
        think: bool,
        model_info: ModelInfo,
    ) -> dict[str, Any]:
        """Build kwargs dict for the OpenAI chat completions API."""
        opts = options or {}
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": _convert_messages_for_openai(messages),
        }
        max_tokens = opts.get("num_predict") or opts.get("max_tokens")
        if max_tokens:
            limit_name = "max_completion_tokens" if model in self._completion_token_models else "max_tokens"
            kwargs[limit_name] = max_tokens
        sampling = request_sampling(model_info, opts, think=think)
        extra_body = {
            name: sampling.pop(key) for key, name in _EXTRA_BODY_SAMPLING.items() if key in sampling
        }
        kwargs.update(sampling)
        if extra_body:
            kwargs["extra_body"] = extra_body
        if tools:
            kwargs["tools"] = _convert_tools(tools)
            kwargs["tool_choice"] = "auto"
        if effort := opts.get("reasoning_effort"):
            kwargs["reasoning_effort"] = effort
        return kwargs

    async def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: bool = False,
        model_info: ModelInfo,
    ) -> ChatResponse:
        """Send a chat request via OpenAI and return a normalized response."""
        kwargs = self._build_kwargs(model, messages, tools, options, think, model_info)
        try:
            try:
                response = await self._client.chat.completions.create(**kwargs, stream=False)
            except Exception as exc:
                if not self._switch_to_completion_tokens(model, kwargs, exc):
                    raise
                response = await self._client.chat.completions.create(**kwargs, stream=False)
        except Exception as exc:
            raise _wrap_error(exc) from exc
        return _normalize_response(response)

    async def chat_stream(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[Callable[..., Any]] | None = None,
        options: dict[str, Any] | None = None,
        think: bool = False,
        model_info: ModelInfo,
    ) -> AsyncGenerator[ChatDelta | ChatResponse, None]:
        """Stream token deltas followed by a final ChatResponse."""
        kwargs = self._build_kwargs(model, messages, tools, options, think, model_info)
        kwargs["stream"] = True
        # Request usage in the last chunk; some compat servers silently ignore this.
        kwargs["stream_options"] = {"include_usage": True}

        content_parts: list[str] = []
        thinking_parts: list[str] = []
        # tool_call accumulator: index → {id, name, arguments_str}
        tc_accum: dict[int, dict[str, str]] = {}
        usage_data: Any = None
        finish_reason: str | None = None

        try:
            try:
                stream = await self._client.chat.completions.create(**kwargs)
            except Exception as exc:
                if not self._switch_to_completion_tokens(model, kwargs, exc):
                    raise
                stream = await self._client.chat.completions.create(**kwargs)
            async for chunk in stream:
                # Some providers send usage on a dedicated empty-choices chunk;
                # others attach it to the final chunk alongside finish_reason.
                if chunk.usage:
                    usage_data = chunk.usage
                if not chunk.choices:
                    continue

                choice = chunk.choices[0]
                if choice.finish_reason:
                    finish_reason = choice.finish_reason

                delta = choice.delta
                chunk_content = delta.content or None
                chunk_thinking = getattr(delta, "reasoning", None) or getattr(delta, "reasoning_content", None) or None

                if chunk_content:
                    content_parts.append(chunk_content)
                if chunk_thinking:
                    thinking_parts.append(chunk_thinking)
                if chunk_content or chunk_thinking:
                    yield ChatDelta(content=chunk_content, thinking=chunk_thinking)

                if delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        if idx not in tc_accum:
                            tc_accum[idx] = {"id": "", "name": "", "arguments": ""}
                        if tc_delta.id:
                            tc_accum[idx]["id"] = tc_delta.id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                tc_accum[idx]["name"] += tc_delta.function.name
                            if tc_delta.function.arguments:
                                tc_accum[idx]["arguments"] += tc_delta.function.arguments
        except Exception as exc:
            raise _wrap_error(exc) from exc

        tool_calls = _build_tool_calls(tc_accum) if tc_accum else None

        yield ChatResponse(
            message=ChatMessage(
                content="".join(content_parts) or None,
                thinking="".join(thinking_parts) or None,
                tool_calls=tool_calls,
            ),
            usage=_extract_usage(usage_data),
            done_reason=_DONE_REASON_MAP.get(finish_reason or "", finish_reason),
        )

    def _switch_to_completion_tokens(self, model: str, kwargs: dict[str, object], exc: Exception) -> bool:
        if "max_tokens" not in kwargs or not _rejects_max_tokens(exc):
            return False
        self._completion_token_models.add(model)
        kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
        return True

    async def list_models(self) -> list[ModelInfo]:
        """Return available models with metadata, cached for 5 minutes.

        Attempts to parse rich fields (context_length, input_modalities) that
        OpenRouter and some compatible endpoints include in model objects.
        Falls back to minimal ModelInfo for endpoints that only return id.
        """
        now = time.monotonic()
        if self._model_cache is not None and now - self._model_cache_at < _MODEL_CACHE_TTL:
            return self._model_cache
        try:
            response = await self._client.models.list()
            results: list[ModelInfo] = []
            for m in response.data:
                results.append(_parse_model_object(m))
            self._model_cache = results
            self._model_cache_at = now
            return self._model_cache
        except Exception as exc:
            raise _wrap_error(exc) from exc

    def invalidate_model_cache(self) -> None:
        """Clear the cached model list so the next call re-fetches."""
        self._model_cache = None
        self._model_cache_at = 0.0


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Model metadata parsing
# ---------------------------------------------------------------------------


def _parse_model_object(m: Model) -> ModelInfo:
    """Extract ModelInfo from an OpenAI SDK model object.

    OpenRouter includes extra fields (context_length, architecture, etc.)
    that the SDK may preserve as extra attributes. Parse them when present.
    """
    discovered = discovered_metadata(m)
    ctx: int | None = discovered.get("context_window", getattr(m, "context_length", None))
    max_out: int | None = discovered.get("max_output_tokens")
    images: bool | None = discovered.get("supports_images")

    # OpenRouter: top_provider.max_completion_tokens
    top_provider = getattr(m, "top_provider", None)
    if top_provider is not None:
        max_out = getattr(top_provider, "max_completion_tokens", None) or max_out
        if isinstance(top_provider, dict):
            max_out = top_provider.get("max_completion_tokens") or max_out

    # OpenRouter: architecture.input_modalities
    arch = getattr(m, "architecture", None)
    if arch is not None:
        modalities = getattr(arch, "input_modalities", None)
        if isinstance(arch, dict):
            modalities = arch.get("input_modalities")
        if isinstance(modalities, list):
            images = "image" in modalities

    # OpenRouter: supported_parameters contains "reasoning" for thinking models
    thinking: bool | None = discovered.get("supports_thinking")
    supported_params = discovered.get(
        "supported_parameters", getattr(m, "supported_parameters", None),
    )
    if isinstance(supported_params, list):
        thinking = any(
            parameter in supported_params
            for parameter in ("reasoning", "reasoning_effort", "thinking", "thinking_budget")
        )

    listed = dict(discovered)
    if isinstance(ctx, int) and not isinstance(ctx, bool) and ctx > 0:
        listed["context_window"] = ctx
    if isinstance(max_out, int) and not isinstance(max_out, bool) and max_out > 0:
        listed["max_output_tokens"] = max_out
    if images is not None:
        listed["supports_images"] = images
    if thinking is not None:
        listed["supports_thinking"] = thinking
    if isinstance(supported_params, list):
        listed["supported_parameters"] = supported_params
    return build_model_info(m.id, "openai_chat", listed)


# ---------------------------------------------------------------------------
# Message conversion
# ---------------------------------------------------------------------------


def _convert_messages_for_openai(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert internal message format to OpenAI's expected format.

    The internal format stores tool_call arguments as dicts; OpenAI expects
    them serialized as JSON strings.  Tool calls also need ``type: "function"``
    added.  Images are converted to content arrays with image_url blocks.
    """
    converted = []
    for msg in messages:
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            openai_tcs = []
            for tc in msg["tool_calls"]:
                func = tc.get("function", {})
                args = func.get("arguments", {})
                openai_tcs.append(
                    {
                        "id": tc.get("id", ""),
                        "type": "function",
                        "function": {
                            "name": func.get("name", ""),
                            "arguments": json.dumps(args) if isinstance(args, dict) else args,
                        },
                    }
                )
            converted.append(
                {
                    "role": "assistant",
                    "content": msg.get("content"),
                    "tool_calls": openai_tcs,
                }
            )
        elif msg.get("images"):
            content_parts: list[dict[str, Any]] = []
            text = msg.get("content")
            if text:
                content_parts.append({"type": "text", "text": text})
            for img in msg["images"]:
                media_type = img.get("media_type", "image/png")
                content_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{img['data']}"},
                    }
                )
            converted.append({"role": msg.get("role", "user"), "content": content_parts})
        else:
            converted.append(msg)
    return converted


# ---------------------------------------------------------------------------
# Tool conversion
# ---------------------------------------------------------------------------


def _convert_tools(tools: list[Callable[..., Any]]) -> list[dict[str, Any]]:
    """Convert Python callables to OpenAI's tool format."""
    # callable_to_json_schema already returns the OpenAI tool schema shape
    # {type: "function", function: {name, description, parameters}}.
    return [callable_to_json_schema(func) for func in tools]


def _build_tool_calls(tc_accum: dict[int, dict[str, str]]) -> list[ToolCall] | None:
    """Convert accumulated streaming tool call fragments to ToolCall objects."""
    result = []
    for tc in tc_accum.values():
        args: dict[str, Any] = {}
        if tc["arguments"]:
            try:
                args = json.loads(tc["arguments"])
            except json.JSONDecodeError:
                args = {}
        result.append(
            ToolCall(
                id=tc["id"] or None,
                function=ToolCallFunction(name=tc["name"], arguments=args),
            )
        )
    return result or None


# ---------------------------------------------------------------------------
# Response normalization
# ---------------------------------------------------------------------------


def _extract_usage(usage: CompletionUsage | None) -> TokenUsage:
    """Extract token counts including cache metrics from an OpenAI usage object.

    OpenAI includes cached prompt tokens in usage.prompt_tokens_details.cached_tokens.
    OpenRouter may include similar fields. Gracefully degrade when absent.
    """
    if usage is None:
        return TokenUsage()

    prompt = getattr(usage, "prompt_tokens", 0) or 0
    completion = getattr(usage, "completion_tokens", 0) or 0

    # OpenAI / OpenRouter: usage.prompt_tokens_details.cached_tokens
    cache_read = 0
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        cache_read = getattr(details, "cached_tokens", 0) or 0

    result = TokenUsage(
        prompt_tokens=prompt,
        completion_tokens=completion,
        cache_read_tokens=cache_read,
    )
    if cache_read:
        logger.debug("cache tokens: read=%d (prompt=%d, completion=%d)", cache_read, prompt, completion)
    return result


def _normalize_response(raw: ChatCompletion) -> ChatResponse:
    """Convert an OpenAI ChatCompletion to our normalized ChatResponse."""
    choice = raw.choices[0]
    msg = choice.message

    tool_calls: list[ToolCall] | None = None
    if msg.tool_calls:
        tool_calls = []
        for tc in msg.tool_calls:
            if tc.type != "function":
                raise ProviderError(f"Unsupported tool call type: {tc.type}", retryable=False)
            args: dict[str, Any] = {}
            if tc.function.arguments:
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
            tool_calls.append(
                ToolCall(
                    id=tc.id,
                    function=ToolCallFunction(name=tc.function.name, arguments=args),
                )
            )

    thinking = getattr(msg, "reasoning", None) or getattr(msg, "reasoning_content", None) or None

    return ChatResponse(
        message=ChatMessage(
            content=msg.content,
            thinking=thinking,
            tool_calls=tool_calls or None,
        ),
        usage=_extract_usage(raw.usage),
        done_reason=_DONE_REASON_MAP.get(choice.finish_reason, choice.finish_reason),
        raw=raw,
    )


# ---------------------------------------------------------------------------
# Error wrapping
# ---------------------------------------------------------------------------


def _extract_api_message(exc: Exception) -> str:
    """Pull the human-readable message out of an OpenAI API error."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        # Direct shape: body = {message: "..."}  (proxy broker path)
        message = body.get("message")
        if isinstance(message, str) and message:
            return message
        # Nested shape: body = {error: {message: "..."}}  (direct API path)
        err = body.get("error")
        if isinstance(err, dict):
            nested = err.get("message")
            if isinstance(nested, str) and nested:
                return nested
    return str(exc)


def _rejects_max_tokens(exc: Exception) -> bool:
    import openai

    if not isinstance(exc, openai.BadRequestError):
        return False
    message = _extract_api_message(exc)
    names_max_tokens = exc.param == "max_tokens" or "max_tokens" in message
    return names_max_tokens and "max_completion_tokens" in message


def _wrap_error(exc: Exception) -> ProviderError:
    """Convert an OpenAI SDK exception into a ProviderError."""
    import openai

    if isinstance(exc, openai.APIStatusError):
        retryable = exc.status_code in _RETRYABLE_STATUS_CODES
        msg = _extract_api_message(exc)
        return ProviderError(msg, retryable=retryable, status_code=exc.status_code, cause=exc)
    if isinstance(exc, openai.APIConnectionError):
        return ProviderError(str(exc), retryable=True, cause=exc)
    return ProviderError(str(exc), retryable=False, cause=exc)
