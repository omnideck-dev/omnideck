"""The provider registry builds each configured provider once."""

from pathlib import Path

import pytest

from llm import provider_adapter
from providers import ProviderRegistry
from settings import SettingsFile

pytestmark = pytest.mark.unit


def _registry(tmp_path: Path, direct: dict | None = None) -> ProviderRegistry:
    settings = SettingsFile(tmp_path)
    settings.save({"direct_providers": direct or {}})
    sockets = tmp_path / "sockets"
    sockets.mkdir(exist_ok=True)
    return ProviderRegistry(settings, sockets_dir=sockets, use_fake=False)


def test_direct_provider_is_cached_until_reset(tmp_path):
    registry = _registry(tmp_path, {"ollama": {"base_url": "http://h:1"}})
    first = registry.get("ollama")
    assert isinstance(first, provider_adapter("ollama"))
    assert registry.get("ollama") is first
    registry.reset("ollama")
    assert registry.get("ollama") is not first


@pytest.mark.parametrize("name", ["anthropic", "openai", "openai_compat", "openrouter"])
def test_brokered_provider_connects_through_its_socket(tmp_path, name):
    registry = _registry(tmp_path)
    (tmp_path / "sockets" / f"llm_{name}.sock").touch()
    assert isinstance(registry.get(name), provider_adapter(name))


def test_provider_without_settings_or_socket_is_not_configured(tmp_path):
    with pytest.raises(ValueError, match="Provider 'anthropic' is not configured"):
        _registry(tmp_path).get("anthropic")

