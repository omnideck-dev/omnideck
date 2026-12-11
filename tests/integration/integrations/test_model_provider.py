"""Real SDK completion and streaming requests through a live-updated LLM broker."""

import json
from dataclasses import replace
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer

from providers import ChatCompletionsApi, ChatDelta, ChatResponse, build_model_info
from integration_catalog import model_provider_catalog
from integrations import call_supervisor
from tests.integration.supervisor.support import broker_pid


async def test_model_requests_use_replaced_credentials_without_tool_grants(integration_app):
    seen = []

    async def completion(request):
        body = await request.json()
        seen.append((request.headers.get("Authorization"), body))
        assert request.headers.get("x-api-key") is None
        if body.get("stream"):
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            for delta, finish in [({"content": "After "}, None), ({"content": "reconnect"}, "stop")]:
                chunk = {
                    "id": "local",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "local",
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                }
                await response.write(f"data: {json.dumps(chunk)}\n\n".encode())
            await response.write(b"data: [DONE]\n\n")
            await response.write_eof()
            return response
        return web.json_response(
            {
                "id": "local",
                "object": "chat.completion",
                "created": 1,
                "model": "local",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Before reconnect"},
                        "finish_reason": "stop",
                    }
                ],
            }
        )

    app = web.Application()
    app.router.add_post("/v1/chat/completions", completion)
    async with TestServer(app) as upstream:
        entry = replace(
            model_provider_catalog()["llm_openai"],
            driver_config={"LLM_PROVIDER": "openai", "LLM_BASE_URL": str(upstream.make_url("/"))},
        )
        async with integration_app({entry.slug: entry}) as h:

            async def rpc(verb, args):
                return await call_supervisor(verb, args, app_sock_path=h.supervisor.app_sock_path)

            added = await rpc(
                "add",
                {
                    "slug": entry.slug,
                    "kind": "model_provider",
                    "label": "Local model",
                    "auth_blob": {"api_key": "old-local-key"},
                },
            )
            provider = ChatCompletionsApi(proxy_socket=Path(added["socket"]))
            model_info = build_model_info("local", "openai_chat", {})
            pid = broker_pid(added["socket"])
            messages = [{"role": "user", "content": "Hello"}]
            before = await provider.chat(model="local", messages=messages, model_info=model_info)
            assert before.message.content == "Before reconnect"
            await rpc(
                "reconnect", {"id": entry.slug, "kind": "model_provider", "auth_blob": {"api_key": "new-local-key"}}
            )
            assert broker_pid(added["socket"]) == pid
            # Reuse the same SDK client after the live credential update.
            chunks = [chunk async for chunk in provider.chat_stream(
                model="local", messages=messages, model_info=model_info,
            )]
            assert (
                "".join(chunk.content or "" for chunk in chunks if isinstance(chunk, ChatDelta))
                == "After reconnect"
            )
            assert isinstance(chunks[-1], ChatResponse)
            assert chunks[-1].message.content == "After reconnect"
            assert [auth for auth, _ in seen] == ["Bearer old-local-key", "Bearer new-local-key"]
            assert all(body["messages"] == messages for _, body in seen)
            assert (await rpc("list", {"kind": "integration"}))["connections"] == []
            providers = (await rpc("list", {"kind": "model_provider"}))["connections"]
            assert [record["id"] for record in providers] == [entry.slug]
            assert not providers[0].get("operation_grants")
