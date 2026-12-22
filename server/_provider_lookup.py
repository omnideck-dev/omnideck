"""Server composition key for the configured LLM providers."""

from aiohttp import web

from providers import ConnectedProviders

PROVIDERS_KEY: web.AppKey[ConnectedProviders] = web.AppKey("providers")

__all__ = ["PROVIDERS_KEY"]
