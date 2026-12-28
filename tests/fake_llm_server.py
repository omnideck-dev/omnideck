"""A Chat Completions server that answers with a test's fake format API."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping
from concurrent.futures import Future
from contextlib import contextmanager
from typing import Any

from aiohttp import web

from providers import ChatDelta, ChatMessage, ChatResponse, ProviderError, TokenUsage, ToolCall
from tests.fake_api import FAKE_MODELS, FakeApi

MODEL_PROVIDER = "openai_compat"


def fake_model_settings(url: str) -> dict[str, Any]:
    return {"direct_providers": {MODEL_PROVIDER: {"base_url": url}}}


def _text(content: object) -> object:
    if not isinstance(content, list):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text")


def _messages(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**message, "content": _text(message.get("content"))} for message in body.get("messages") or []]


def _named_tool(name: str) -> Callable[..., None]:
    def tool() -> None:
        return None

    tool.__name__ = name
    return tool


def _request(body: dict[str, Any]) -> dict[str, Any]:
    return {
        "model": str(body.get("model", "")),
        "messages": _messages(body),
        "tools": [_named_tool(tool["function"]["name"]) for tool in body.get("tools") or []],
    }


def _wire_tool_calls(calls: list[ToolCall]) -> list[dict[str, Any]]:
    return [
        {
            "index": index,
            "id": call.id,
            "type": "function",
            "function": {"name": call.function.name, "arguments": json.dumps(call.function.arguments)},
        }
        for index, call in enumerate(calls)
    ]


def _wire_usage(usage: TokenUsage | None) -> dict[str, int] | None:
    if usage is None or not (usage.prompt_tokens or usage.completion_tokens):
        return None
    return {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.prompt_tokens + usage.completion_tokens,
    }


def _finish_reason(response: ChatResponse) -> str:
    return "tool_calls" if response.message.tool_calls else "stop"


def _chunk(model: str, delta: dict[str, Any], finish_reason: str | None = None) -> dict[str, Any]:
    return {
        "id": "chatcmpl-fake",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }


def _error(message: str) -> web.Response:
    return web.json_response({"error": {"message": message, "type": "fake_error"}}, status=400)


def _wire_message(message: ChatMessage) -> dict[str, Any]:
    wire: dict[str, Any] = {"role": "assistant", "content": message.content}
    if message.thinking:
        wire["reasoning_content"] = message.thinking
    if message.tool_calls:
        wire["tool_calls"] = _wire_tool_calls(message.tool_calls)
    return wire


async def _complete(api: Any, asked: dict[str, Any]) -> web.Response:
    try:
        response = await api.chat(**asked)
    except (ProviderError, RuntimeError) as exc:
        return _error(str(exc))
    return web.json_response({
        "id": "chatcmpl-fake",
        "object": "chat.completion",
        "created": 0,
        "model": asked["model"],
        "choices": [{"index": 0, "message": _wire_message(response.message), "finish_reason": _finish_reason(response)}],
        "usage": _wire_usage(response.usage),
    })


async def _stream(
    request: web.Request,
    model: str,
    chunks: AsyncGenerator[ChatDelta | ChatResponse, None],
) -> web.StreamResponse:
    try:
        first = await anext(chunks)
    except (ProviderError, RuntimeError) as exc:
        return _error(str(exc))
    stream = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
    await stream.prepare(request)

    async def send(data: object) -> None:
        await stream.write(f"data: {json.dumps(data)}\n\n".encode())

    item: ChatDelta | ChatResponse | None = first
    streamed = False
    try:
        while item is not None:
            if isinstance(item, ChatDelta):
                streamed = True
                delta = {"content": item.content} if item.content else {}
                if item.thinking:
                    delta["reasoning_content"] = item.thinking
                await send(_chunk(model, delta))
            else:
                message = _wire_message(item.message)
                if streamed:
                    message = {key: value for key, value in message.items() if key == "tool_calls"}
                await send(_chunk(model, message))
                await send(_chunk(model, {}, _finish_reason(item)))
                if usage := _wire_usage(item.usage):
                    await send({"id": "chatcmpl-fake", "object": "chat.completion.chunk", "created": 0,
                                "model": model, "choices": [], "usage": usage})
            item = await anext(chunks, None)
    except (ProviderError, RuntimeError) as exc:
        await send({"error": {"message": str(exc), "type": "fake_error"}})
    else:
        await stream.write(b"data: [DONE]\n\n")
    await stream.write_eof()
    return stream


def chat_completions_app(api: Any, models: Mapping[str, dict[str, Any]] = FAKE_MODELS) -> web.Application:
    async def list_models(_request: web.Request) -> web.Response:
        return web.json_response({
            "object": "list",
            "data": [
                {"id": name, "object": "model", "created": 0, "owned_by": "fake", **metadata}
                for name, metadata in models.items()
            ],
        })

    async def complete(request: web.Request) -> web.StreamResponse:
        body = await request.json()
        asked = _request(body)
        if body.get("stream"):
            return await _stream(request, asked["model"], api.chat_stream(**asked))
        return await _complete(api, asked)

    app = web.Application(client_max_size=64 * 1024 * 1024)
    app.router.add_get("/v1/models", list_models)
    app.router.add_post("/v1/chat/completions", complete)
    return app


@contextmanager
def fake_llm_server() -> Iterator[str]:
    """Serve the scripted fake model on a free local port and yield its ``/v1`` URL."""
    ready: Future[tuple[str, asyncio.AbstractEventLoop, asyncio.Event]] = Future()

    async def serve() -> None:
        runner = web.AppRunner(chat_completions_app(FakeApi()))
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        host, port = runner.addresses[0][:2]
        stopped = asyncio.Event()
        ready.set_result((f"http://{host}:{port}/v1", asyncio.get_running_loop(), stopped))
        try:
            await stopped.wait()
        finally:
            await runner.cleanup()

    def run() -> None:
        try:
            asyncio.run(serve())
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
            raise

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    url, loop, stopped = ready.result(timeout=10)
    try:
        yield url
    finally:
        loop.call_soon_threadsafe(stopped.set)
        thread.join(timeout=10)
