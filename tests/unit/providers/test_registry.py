"""The provider registry builds each configured provider once."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from providers import ProviderClients
from settings import SettingsFile

pytestmark = pytest.mark.unit


def _registry(tmp_path: Path, settings: dict[str, Any] | None = None, *, use_fake: bool = False) -> ProviderClients:
    file = SettingsFile(tmp_path)
    file.save({"direct_providers": {}, **(settings or {})})
    sockets = tmp_path / "sockets"
    sockets.mkdir(exist_ok=True)
    return ProviderClients(file, sockets_dir=sockets, use_fake=use_fake)


def _direct(name: str, base_url: str) -> dict[str, Any]:
    return {"direct_providers": {name: {"base_url": base_url}}}


def _sdk_client() -> MagicMock:
    client = MagicMock()
    client.models.list = AsyncMock(return_value=SimpleNamespace(data=[SimpleNamespace(id="m")]))
    return client


class _Gateway:
    def __init__(self, payload: Any) -> None:
        self.payload = payload
        self.urls: list[str] = []
        self.status = 200

    def __call__(self, **kwargs: Any) -> "_Gateway":
        return self

    async def __aenter__(self) -> "_Gateway":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    def get(self, url: str) -> "_Gateway":
        self.urls.append(url)
        return self

    async def text(self) -> str:
        return json.dumps(self.payload)


def test_client_is_cached_until_reset(tmp_path):
    registry = _registry(tmp_path, _direct("ollama", "http://h:1"))

    with patch("ollama.AsyncClient"):
        first = registry.get_client("ollama")
        cached = registry.get_client("ollama")
        registry.reset_client("ollama")
        after_one = registry.get_client("ollama")
        registry.reset_client()
        after_all = registry.get_client("ollama")

    assert cached is first
    assert after_one is not first
    assert after_all is not after_one


def test_direct_ollama_connects_to_its_base_url(tmp_path):
    registry = _registry(tmp_path, _direct("ollama", "http://localhost:11434"))

    with patch("ollama.AsyncClient") as sdk:
        registry.get_client("ollama")

    assert sdk.call_args.kwargs["host"] == "http://localhost:11434"


async def test_direct_provider_connects_to_its_base_url(tmp_path):
    registry = _registry(tmp_path, _direct("openai", "http://lm-studio:1234/v1"))

    with patch("openai.AsyncOpenAI", return_value=_sdk_client()) as sdk:
        [model] = await registry.get_client("openai").list_models()

    assert sdk.call_args.kwargs["base_url"] == "http://lm-studio:1234/v1"
    assert model.request_format == "openai_responses"


@pytest.mark.parametrize(
    ("name", "sdk", "request_format"),
    [
        ("anthropic", "anthropic", "anthropic_messages"),
        ("openai", "openai", "openai_responses"),
        ("openai_compat", "openai", "openai_chat"),
        ("openrouter", "openai", "openai_chat"),
    ],
)
async def test_brokered_provider_connects_through_its_socket(tmp_path, name, sdk, request_format):
    registry = _registry(tmp_path)
    socket = tmp_path / "sockets" / f"llm_{name}.sock"
    socket.touch()

    with (
        patch("httpx.AsyncHTTPTransport") as openai_transport,
        patch("httpx2.AsyncHTTPTransport") as anthropic_transport,
        patch("anthropic.AsyncAnthropic", return_value=_sdk_client()) as anthropic_sdk,
        patch("openai.AsyncOpenAI", return_value=_sdk_client()) as openai_sdk,
    ):
        [model] = await registry.get_client(name).list_models()

    [used] = [client for client in (anthropic_sdk, openai_sdk) if client.called]
    assert used is {"anthropic": anthropic_sdk, "openai": openai_sdk}[sdk]
    assert used.call_args.kwargs["api_key"] == "proxy"
    transport = {"anthropic": anthropic_transport, "openai": openai_transport}[sdk]
    assert transport.call_args.kwargs["uds"] == str(socket)
    assert model.request_format == request_format


def test_provider_without_settings_or_socket_is_not_configured(tmp_path):
    with pytest.raises(ValueError, match="Provider 'anthropic' is not configured"):
        _registry(tmp_path).get_client("anthropic")


def test_unknown_provider_is_refused(tmp_path):
    with pytest.raises(ValueError, match="Unknown LLM provider"):
        _registry(tmp_path).get_client("unknown")


def test_aperture_is_refused_while_its_switch_is_off(tmp_path):
    registry = _registry(tmp_path, {**_direct("aperture", "http://ai.example.ts.net"), "aperture_enabled": False})

    with pytest.raises(ValueError, match="turned off"):
        registry.get_client("aperture")


async def test_aperture_connects_to_its_gateway_when_turned_on(tmp_path):
    registry = _registry(tmp_path, {**_direct("aperture", "http://ai.example.ts.net"), "aperture_enabled": True})
    gateway = _Gateway({"data": [{"id": "gpt-5.4", "supported_endpoints": ["/v1/messages"]}]})

    with patch("aiohttp.ClientSession", gateway):
        [model] = await registry.get_client("aperture").list_models()

    assert gateway.urls == ["http://ai.example.ts.net/v1/models"]
    assert model.request_format == "anthropic_messages"


@pytest.mark.parametrize(
    ("name", "request_format"),
    [
        ("anthropic", "anthropic_messages"),
        ("openai", "openai_responses"),
        ("openrouter", "openai_chat"),
        ("ollama", "ollama"),
    ],
)
async def test_fake_client_lists_models_in_the_providers_request_format(tmp_path, name, request_format):
    registry = _registry(tmp_path, use_fake=True)

    models = await registry.get_client(name).list_models()

    assert models
    assert {model.request_format for model in models} == {request_format}
