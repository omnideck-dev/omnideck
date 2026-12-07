"""The models API.

Focused on: ``?provider=`` being required, error sanitization (no raw
credentials leak to responses), and refresh invalidation.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from providers import ModelInfo, ProviderError

from tests.unit.server.support import StubProviders

pytestmark = pytest.mark.unit


def _model_client(**list_models) -> MagicMock:
    provider = MagicMock()
    provider.list_models = AsyncMock(**list_models)
    return provider


async def _client(start_server, provider=None, error: Exception | None = None):
    def provider_for(name: str):
        assert name == "ollama"
        if error is not None:
            raise error
        return provider

    return await start_server(providers=StubProviders(provider_for))


@pytest.mark.parametrize("method,path", [("get", "/api/models"), ("post", "/api/models/refresh")])
async def test_provider_query_is_required(start_server, method, path):
    client = await _client(start_server)
    assert (await getattr(client, method)(path)).status == 400


async def test_unknown_provider_is_400(start_server):
    client = await _client(start_server, error=ValueError("not configured"))
    assert (await client.get("/api/models?provider=ollama")).status == 400


async def test_returns_models_list(start_server):
    models = [
        ModelInfo(
            name="gpt-4", supports_images=True, capabilities=["vision"],
            request_format="openai_responses", inference_controls=["temperature", "top_p"],
        ),
        ModelInfo(name="gpt-3.5", request_format="openai_responses"),
    ]
    client = await _client(start_server, _model_client(return_value=models))
    resp = await client.get("/api/models?provider=ollama")
    assert resp.status == 200
    body = await resp.json()
    assert [m["name"] for m in body["models"]] == ["gpt-4", "gpt-3.5"]
    assert body["models"][0]["request_format"] == "openai_responses"
    assert body["models"][0]["inference_controls"] == ["temperature", "top_p"]


async def test_provider_error_message_is_sanitized(start_server):
    exc = ProviderError("Connection refused to api.key=sk-secret-abc123", retryable=True)
    client = await _client(start_server, _model_client(side_effect=exc))
    resp = await client.get("/api/models?provider=ollama")
    assert resp.status == 503
    body = await resp.json()
    assert body["error"] == "provider_unreachable"
    assert body["provider"] == "ollama"
    assert "sk-secret-abc123" not in body["message"]
    assert "Connection refused" in body["message"]


async def test_status_code_surfaced_in_message(start_server):
    exc = ProviderError(
        "Error code: 401 - {'error': {'message': 'Invalid API key'}} sk-abc123456789",
        retryable=False, status_code=401,
    )
    client = await _client(start_server, _model_client(side_effect=exc))
    resp = await client.get("/api/models?provider=ollama")
    body = await resp.json()
    assert resp.status == 503
    assert "sk-abc123456789" not in body["message"]
    assert "401" in body["message"]
    assert "Invalid API key" in body["message"]


async def test_generic_exception_message_is_sanitized(start_server):
    client = await _client(start_server, _model_client(side_effect=RuntimeError("internal error with Bearer sk-top-secret")))
    resp = await client.get("/api/models?provider=ollama")
    body = await resp.json()
    assert resp.status == 503
    assert "sk-top-secret" not in body["message"]
    assert "internal error" in body["message"]


async def test_refresh_invalidates_the_provider_model_cache(start_server):
    provider = _model_client()
    client = await _client(start_server, provider)
    resp = await client.post("/api/models/refresh?provider=ollama")
    assert resp.status == 200
    assert (await resp.json())["ok"] is True
    provider.invalidate_model_cache.assert_called_once()
