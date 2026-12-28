"""Tests for Tailscale Aperture model discovery and its gateway URL."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx2
import pytest

from providers import ModelInfo, ProviderCatalog, ProviderClient, ProviderError

from tests.provider_clients import client_for

pytestmark = pytest.mark.unit

GATEWAY = "http://aperture.example"


def _entry(
    model: str,
    upstream: str,
    endpoints: list[str] | None,
    **fields: Any,
) -> dict[str, Any]:
    """Build a ``/v1/models`` entry shaped like a real Aperture response."""
    entry: dict[str, Any] = {
        "id": model,
        "object": "model",
        "metadata": {
            "provider": {
                "id": upstream,
                "name": upstream.title(),
                "description": "",
                "requires_client_auth": False,
                "upstream": "default",
            },
        },
        "owned_by": "ts-llm-proxy",
        **fields,
    }
    if endpoints is not None:
        entry["supported_endpoints"] = endpoints
    return entry


def _payload() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [
            _entry(
                "claude-haiku-5-5", "cheap-anthropic", ["/v1/messages"],
                display_name="Claude Haiku 5.5",
                context_window_tokens=1_000_000,
                max_output_tokens=128_000,
            ),
            _entry(
                "claude-haiku-5-5", "expensive-anthropic", ["/v1/messages"],
                display_name="Claude Haiku 5.5",
                context_window_tokens=200_000,
                max_output_tokens=64_000,
            ),
            _entry("gpt-5.4", "openai", ["/v1/responses", "/v1/chat/completions"]),
            _entry("us.moonshotai.kimi-k3", "bedrock-open-weight", ["/v1/chat/completions"]),
            _entry("gemini-3", "gemini", ["/v1beta/models/gemini-3:generateContent"]),
        ],
    }


class _Response:
    def __init__(self, payload: Any) -> None:
        self.status = 200
        self._payload = payload

    async def __aenter__(self) -> _Response:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def text(self) -> str:
        return json.dumps(self._payload)


class _Gateway:
    """Stands in for an aiohttp session talking to the gateway."""

    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.urls: list[str] = []

    def __call__(self, **kwargs: Any) -> _Gateway:
        return self

    async def __aenter__(self) -> _Gateway:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    def get(self, url: str) -> _Response:
        self.urls.append(url)
        return _Response(self.payload)


def _aperture(tmp_path: Path) -> ProviderClient:
    return client_for(tmp_path, "aperture")


async def _models(tmp_path: Path, payload: Any) -> dict[str, ModelInfo]:
    with patch("aiohttp.ClientSession", _Gateway(payload)):
        return {model.name: model for model in await _aperture(tmp_path).list_models()}


async def _list_error(tmp_path: Path, payload: Any) -> str:
    with pytest.raises(ProviderError) as caught:
        await _models(tmp_path, payload)
    return str(caught.value)


async def test_each_model_uses_the_best_endpoint_it_supports(tmp_path: Path) -> None:
    served = await _models(tmp_path, _payload())

    assert served["cheap-anthropic/claude-haiku-5-5"].request_format == "anthropic_messages"
    assert served["openai/gpt-5.4"].request_format == "openai_responses"
    assert served["bedrock-open-weight/us.moonshotai.kimi-k3"].request_format == "openai_chat"


async def test_models_with_only_unsupported_endpoints_are_hidden(tmp_path: Path) -> None:
    served = await _models(tmp_path, _payload())

    assert "gemini/gemini-3" not in served


async def test_each_upstream_of_one_model_is_its_own_model_with_its_own_limits(tmp_path: Path) -> None:
    served = await _models(tmp_path, _payload())

    cheap = served["cheap-anthropic/claude-haiku-5-5"]
    expensive = served["expensive-anthropic/claude-haiku-5-5"]
    assert cheap.display_name == "Claude Haiku 5.5 · cheap-anthropic"
    assert expensive.display_name == "Claude Haiku 5.5 · expensive-anthropic"
    assert (cheap.context_window, cheap.max_output_tokens) == (1_000_000, 128_000)
    assert (expensive.context_window, expensive.max_output_tokens) == (200_000, 64_000)
    assert cheap.wire_api == "Anthropic Messages"


async def test_each_upstream_of_one_model_keeps_its_own_format(tmp_path: Path) -> None:
    served = await _models(tmp_path, {
        "data": [
            _entry("gpt-5.4", "chat-only", ["/v1/chat/completions"]),
            _entry("gpt-5.4", "full", ["/v1/responses", "/v1/chat/completions"]),
        ],
    })

    assert served["chat-only/gpt-5.4"].request_format == "openai_chat"
    assert served["full/gpt-5.4"].request_format == "openai_responses"


async def test_entry_without_a_provider_id_keeps_its_bare_id(tmp_path: Path) -> None:
    entry = _entry("company-model", "internal", ["/v1/chat/completions"])
    del entry["metadata"]

    served = await _models(tmp_path, {"data": [entry]})

    assert list(served) == ["company-model"]
    assert served["company-model"].display_name == "company-model"


async def test_entry_without_endpoints_defaults_to_chat_completions(tmp_path: Path) -> None:
    served = await _models(tmp_path, {"data": [_entry("company-model", "internal", None)]})

    assert served["internal/company-model"].request_format == "openai_chat"


async def test_upstreams_that_need_the_callers_own_key_are_hidden(tmp_path: Path) -> None:
    passthrough = _entry("gpt-5.4", "passthrough", ["/v1/responses"])
    passthrough["metadata"]["provider"]["requires_client_auth"] = True

    assert "did not return any models" in await _list_error(tmp_path, {"data": [passthrough]})


async def test_malformed_entries_are_skipped(tmp_path: Path) -> None:
    served = await _models(tmp_path, {
        "data": [
            "not-an-object",
            {"supported_endpoints": ["/v1/messages"]},
            {"id": "   "},
            _entry("gpt-5.4", "openai", ["/v1/responses"]),
        ],
    })

    assert list(served) == ["openai/gpt-5.4"]


async def test_model_list_fills_missing_details_from_the_known_model_catalog(tmp_path: Path) -> None:
    served = await _models(tmp_path, {
        "data": [_entry("gpt-5.6-luna", "openai", ["/v1/responses", "/v1/chat/completions"])],
    })

    model = served["openai/gpt-5.6-luna"]
    assert model.display_name == "gpt-5.6-luna · openai"
    assert model.request_format == "openai_responses"
    assert model.context_window == 1_050_000
    assert model.max_output_tokens == 128_000
    assert model.supports_thinking is True
    assert model.thinking_levels == ["none", "low", "medium", "high", "xhigh", "max"]
    assert model.inference_controls is not None
    assert "reasoning_effort" in model.inference_controls
    assert "temperature" not in model.inference_controls


async def test_anthropic_model_gets_anthropic_thinking_levels(tmp_path: Path) -> None:
    served = await _models(tmp_path, {"data": [_entry("claude-sonnet-5-5", "anthropic", ["/v1/messages"])]})

    model = served["anthropic/claude-sonnet-5-5"]
    assert model.request_format == "anthropic_messages"
    assert model.thinking_control == "reasoning_effort"
    assert model.thinking_levels == ["low", "medium", "high", "xhigh", "max"]
    assert model.thinking_default == "high"


@pytest.mark.parametrize("request_format", ["openai_responses", "openai_chat", "anthropic_messages"])
async def test_requests_are_left_unsigned_for_aperture(tmp_path: Path, request_format: str) -> None:
    sent: list[httpx2.Request] = []

    async def send(client: httpx2.AsyncClient, request: httpx2.Request, **kwargs: Any) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(400, json={"error": {"message": "stop here"}}, request=request)

    with (
        patch.dict(
            "os.environ",
            {"OPENAI_API_KEY": "sk-set", "ANTHROPIC_API_KEY": "sk-ant-set", "ANTHROPIC_AUTH_TOKEN": "ant-token-set"},
        ),
        patch.object(httpx2.AsyncClient, "send", send),
    ):
        client = _aperture(tmp_path)
        with pytest.raises(ProviderError):
            await client.chat(
                model="m",
                messages=[{"role": "user", "content": "hi"}],
                model_info=ModelInfo.from_listing("m", request_format, {}),
            )

    [request] = sent
    assert str(request.url).startswith(GATEWAY)
    assert "authorization" not in request.headers
    assert "x-api-key" not in request.headers


@pytest.mark.parametrize(
    ("upstream", "endpoint"),
    [("openai", "/v1/responses"), ("openai-chat", "/v1/chat/completions")],
)
async def test_request_sends_the_name_pinned_to_its_upstream(tmp_path: Path, upstream: str, endpoint: str) -> None:
    payload = {"data": [_entry("gpt-5.4", upstream, [endpoint])]}
    sent: list[httpx2.Request] = []

    async def send(client: httpx2.AsyncClient, request: httpx2.Request, **kwargs: Any) -> httpx2.Response:
        sent.append(request)
        return httpx2.Response(400, json={"error": {"message": "stop here"}}, request=request)

    with patch("aiohttp.ClientSession", _Gateway(payload)), patch.object(httpx2.AsyncClient, "send", send):
        client = _aperture(tmp_path)
        with pytest.raises(ProviderError):
            await client.chat(model=f"{upstream}/gpt-5.4", messages=[{"role": "user", "content": "hi"}])

    [request] = sent
    assert request.url.path == endpoint
    assert json.loads(request.content)["model"] == f"{upstream}/gpt-5.4"


async def test_discovery_reads_only_the_model_list(tmp_path: Path) -> None:
    gateway = _Gateway(_payload())

    with patch("aiohttp.ClientSession", gateway):
        await _aperture(tmp_path).list_models()

    assert gateway.urls == [f"{GATEWAY}/v1/models"]


async def test_list_models_discovers_once_and_invalidation_refreshes(tmp_path: Path) -> None:
    gateway = _Gateway(_payload())

    with patch("aiohttp.ClientSession", gateway):
        client = _aperture(tmp_path)
        first = await client.list_models()
        second = await client.list_models()
        discovered = len(gateway.urls)
        client.invalidate_model_cache()
        await client.list_models()

    assert first == second
    assert discovered == 1
    assert len(gateway.urls) == 2


async def test_reachable_gateway_without_supported_models_is_clear(tmp_path: Path) -> None:
    message = await _list_error(tmp_path, {
        "data": [_entry("gemini-3", "gemini", ["/v1beta/models/gemini-3:generateContent"])],
    })

    assert "did not return any models" in message
    assert "/v1beta/models/gemini-3:generateContent" in message


async def test_identity_without_granted_models_is_clear(tmp_path: Path) -> None:
    assert "no granted models" in await _list_error(tmp_path, {"object": "list", "data": []})


@pytest.mark.parametrize("payload", [{"providers": []}, ["gpt-5.4"]])
async def test_unexpected_catalog_is_clear(tmp_path: Path, payload: Any) -> None:
    assert "unexpected model catalog" in await _list_error(tmp_path, payload)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ai.example.ts.net", "http://ai.example.ts.net"),
        ("http://ai.example.ts.net:8080/", "http://ai.example.ts.net:8080"),
        ("http://ai.example.ts.net/ui/", "http://ai.example.ts.net"),
        ("http://ai.example.ts.net/ui/chat/providers", "http://ai.example.ts.net"),
        ("http://ai.example.ts.net/v1", "http://ai.example.ts.net"),
        ("http://ai.example.ts.net/v1/models", "http://ai.example.ts.net"),
        ("http://ai.example.ts.net/bedrock", "http://ai.example.ts.net"),
    ],
)
def test_gateway_url_accepts_common_gateway_forms(value: str, expected: str) -> None:
    assert ProviderCatalog["aperture"].check_url(value) == expected


def test_gateway_url_rejects_unknown_path() -> None:
    with pytest.raises(ValueError, match="gateway root"):
        ProviderCatalog["aperture"].check_url("http://ai.example.ts.net/something-else")


def test_gateway_url_rejects_embedded_credentials() -> None:
    with pytest.raises(ValueError, match="without embedded credentials"):
        ProviderCatalog["aperture"].check_url("http://user:secret@ai.example.ts.net")
