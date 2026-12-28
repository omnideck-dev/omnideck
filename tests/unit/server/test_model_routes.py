"""The models API.

Focused on: ``?provider=`` being required, error sanitization (no raw
credentials leak to responses), and refresh invalidation.
"""

import json

import pytest

from tests.fake_api import FakeApi
from tests.fake_llm_server import MODEL_PROVIDER, chat_completions_app, fake_model_settings
from tests.unit.server.support import failing_app

pytestmark = pytest.mark.unit

MODELS = f"/api/models?provider={MODEL_PROVIDER}"


async def _model_names(client) -> list[str]:
    response = await client.get(MODELS)
    assert response.status == 200
    return [model["name"] for model in (await response.json())["models"]]


@pytest.fixture
def start_with_models(start_server, aiohttp_server, settings):
    async def start(models: dict[str, dict]):
        server = await aiohttp_server(chat_completions_app(FakeApi(), models))
        settings.save(fake_model_settings(str(server.make_url("/v1"))))
        return await start_server()

    return start


@pytest.fixture
def failed_listing(start_server, aiohttp_server, settings):
    async def fail(status: int, error: str) -> dict:
        server = await aiohttp_server(failing_app(status, json.dumps({"error": error})))
        settings.save({"direct_providers": {"ollama": {"base_url": str(server.make_url("/"))}}})
        response = await (await start_server()).get("/api/models?provider=ollama")
        assert response.status == 503
        return await response.json()

    return fail


@pytest.mark.parametrize("method,path", [("get", "/api/models"), ("post", "/api/models/refresh")])
async def test_provider_query_is_required(start_server, method, path):
    client = await start_server()
    assert (await getattr(client, method)(path)).status == 400


@pytest.mark.parametrize(("provider", "error"), [
    ("ollama", "Provider 'ollama' is not configured"), ("nope", "Unknown LLM provider: 'nope'"),
])
async def test_provider_that_is_not_connected_is_400(start_server, provider, error):
    response = await (await start_server()).get(f"/api/models?provider={provider}")
    assert response.status == 400
    assert error in (await response.json())["error"]


async def test_returns_models_list(start_with_models):
    client = await start_with_models({"gpt-4": {"supports_images": True}, "gpt-3.5": {}})
    resp = await client.get(MODELS)
    assert resp.status == 200
    body = await resp.json()
    assert [m["name"] for m in body["models"]] == ["gpt-4", "gpt-3.5"]
    assert body["models"][0]["request_format"] == "openai_chat"
    assert body["models"][0]["supports_images"] is True
    assert {"temperature", "top_p"} <= set(body["models"][0]["inference_controls"])


async def test_provider_error_message_is_sanitized(failed_listing):
    body = await failed_listing(400, "Connection refused to api.key=sk-secret-abc123")
    assert body["error"] == "provider_unreachable"
    assert body["provider"] == "ollama"
    assert "sk-secret-abc123" not in body["message"]
    assert "Connection refused" in body["message"]


async def test_status_code_surfaced_in_message(failed_listing):
    body = await failed_listing(401, "Invalid API key sk-abc123456789")
    assert "sk-abc123456789" not in body["message"]
    assert "401" in body["message"]
    assert "Invalid API key" in body["message"]


async def test_refresh_lists_models_added_since_the_last_listing(start_with_models):
    models: dict[str, dict] = {"first": {}}
    client = await start_with_models(models)
    assert await _model_names(client) == ["first"]
    models["second"] = {}
    assert await _model_names(client) == ["first"]

    resp = await client.post(f"/api/models/refresh?provider={MODEL_PROVIDER}")

    assert resp.status == 200
    assert (await resp.json())["ok"] is True
    assert await _model_names(client) == ["first", "second"]
