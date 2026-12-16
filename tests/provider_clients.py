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
    """A provider's model list that returns *models*, or raises *error*, and counts its cache clears."""

    def __init__(self, *models: ModelInfo, error: Exception | None = None) -> None:
        self.models = list(models)
        self.error = error
        self.invalidations = 0

    async def list_models(self) -> list[ModelInfo]:
        if self.error is not None:
            raise self.error
        return list(self.models)

    def invalidate_model_cache(self) -> None:
        self.invalidations += 1


def listing_client(*models: ModelInfo, error: Exception | None = None) -> ProviderClient:
    return ProviderClient(ListedModels(*models, error=error), {})
