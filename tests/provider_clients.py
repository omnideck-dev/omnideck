"""Real provider clients around the fake format APIs that tests script."""

from __future__ import annotations

from providers import FormatApi, ModelInfo, ProviderClient, RequestFormat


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
