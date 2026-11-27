"""Server composition key for the configured LLM providers."""

from aiohttp import web

from providers import ProviderSource

PROVIDERS_KEY: web.AppKey[ProviderSource] = web.AppKey("providers")

__all__ = ["PROVIDERS_KEY"]
