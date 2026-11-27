"""Tests for the provider registry and get_provider factory."""

from pathlib import Path

import pytest

from llm import provider_adapter
from settings import load_config
from providers import get_provider, reset_provider
from settings import save_settings

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def sockets_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point broker sockets at an empty temp dir and clear the provider cache."""
    monkeypatch.delenv("MOCK_LLM", raising=False)
    directory = tmp_path / "sockets"
    directory.mkdir()
    monkeypatch.setattr(load_config().integrations, "sockets_dir", str(directory))
    reset_provider()
    yield directory
    reset_provider()


def _direct(name: str, base_url: str) -> None:
    save_settings({"direct_providers": {name: {"base_url": base_url}}})


def test_returns_direct_ollama_provider():
    """Ollama configured as a direct provider connects directly."""
    _direct("ollama", "http://localhost:11434")
    assert isinstance(get_provider("ollama"), provider_adapter("ollama"))


def test_caches_by_name():
    _direct("ollama", "http://localhost:11434")
    assert get_provider("ollama") is get_provider("ollama")


def test_reset_clears_one():
    _direct("ollama", "http://localhost:11434")
    p1 = get_provider("ollama")
    reset_provider("ollama")
    assert get_provider("ollama") is not p1


def test_reset_clears_all():
    _direct("ollama", "http://localhost:11434")
    p1 = get_provider("ollama")
    reset_provider()
    assert get_provider("ollama") is not p1


def test_unknown_provider_raises():
    with pytest.raises(ValueError, match="Unknown LLM provider: 'unknown'. Available: "):
        get_provider("unknown")


def test_direct_with_base_url():
    """A direct provider entry connects straight to its base URL."""
    _direct("openai", "http://lm-studio:1234/v1")
    provider = get_provider("openai")
    assert isinstance(provider, provider_adapter("openai"))
    assert "lm-studio" in str(provider._client.base_url)


def test_brokered_via_socket(sockets_dir: Path):
    """No direct entry but a broker socket exists, so connect through it."""
    (sockets_dir / "llm_openai.sock").touch()
    provider = get_provider("openai")
    assert isinstance(provider, provider_adapter("openai"))
    assert provider._client.base_url.host == "localhost"


@pytest.mark.parametrize("name", ["anthropic", "openai_compat", "openrouter"])
def test_brokered_providers_use_their_adapter(sockets_dir: Path, name: str):
    """Each brokered provider finds its socket by name and uses its adapter."""
    (sockets_dir / f"llm_{name}.sock").touch()
    assert isinstance(get_provider(name), provider_adapter(name))


def test_not_configured_raises():
    """A provider with no direct entry and no broker socket gives a clear error."""
    with pytest.raises(ValueError, match="Provider 'anthropic' is not configured — add it on the Providers page"):
        get_provider("anthropic")
