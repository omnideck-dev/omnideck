"""Real provider clients for tests."""

from __future__ import annotations

from pathlib import Path

from providers import ConnectedProviders, FormatApi, ModelInfo, ProviderCatalog, ProviderClient, RequestFormat
from settings import SettingsFile


class ListsNoModels:
    """The model list half of a fake format API, for fakes that list no models."""

    request_format: RequestFormat = "ollama"

    async def list_models(self) -> list[ModelInfo]:
        return []

    def invalidate_model_cache(self) -> None:
        return None


def provider_client(api: FormatApi, request_format: RequestFormat | None = None) -> ProviderClient:
    return ProviderClient(api, {request_format or api.request_format: api})


class ListedModels:
    """A provider's model list that returns *models*."""

    def __init__(self, *models: ModelInfo) -> None:
        self.models = list(models)

    async def list_models(self) -> list[ModelInfo]:
        return list(self.models)

    def invalidate_model_cache(self) -> None:
        return None


def listing_client(*models: ModelInfo) -> ProviderClient:
    return ProviderClient(ListedModels(*models), {})


def client_for(tmp_path: Path, name: str) -> ProviderClient:
    provider = ProviderCatalog[name]
    settings = SettingsFile(tmp_path)
    sockets_dir = tmp_path / "sockets"
    sockets_dir.mkdir(exist_ok=True)
    if provider.base_url == "none":
        (sockets_dir / f"llm_{name}.sock").touch()
    else:
        settings.save({"direct_providers": {name: {"base_url": f"http://{name}.example"}}})
        if provider.enabled_setting:
            settings.save({provider.enabled_setting: True})
    return ConnectedProviders(settings, sockets_dir=sockets_dir).get_client(name)
