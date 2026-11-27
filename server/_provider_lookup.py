"""Server composition key for resolving a configured LLM provider by name."""

from collections.abc import Callable

from aiohttp import web

from llm import Provider

GET_PROVIDER_KEY: web.AppKey[Callable[[str], Provider]] = web.AppKey("get_provider")
