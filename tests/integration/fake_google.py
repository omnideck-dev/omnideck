"""Send requests for Google's real OAuth addresses to a local test server."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest
import requests

GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


def redirect_google(monkeypatch: pytest.MonkeyPatch, *, auth_url: str, token_url: str) -> None:
    """Route the aiohttp and requests calls for Google's OAuth addresses to the given local ones."""
    routes = {GOOGLE_AUTH_URI: auth_url, GOOGLE_TOKEN_URI: token_url}

    def target(url: Any) -> Any:
        for prefix, local in routes.items():
            if str(url).startswith(prefix):
                return local + str(url)[len(prefix):]
        return url

    aiohttp_get, aiohttp_post = aiohttp.ClientSession.get, aiohttp.ClientSession.post
    requests_request = requests.Session.request

    def redirected_get(self: aiohttp.ClientSession, url: Any, **kwargs: Any) -> Any:
        return aiohttp_get(self, target(url), **kwargs)

    def redirected_post(self: aiohttp.ClientSession, url: Any, **kwargs: Any) -> Any:
        return aiohttp_post(self, target(url), **kwargs)

    def redirected_requests(self: requests.Session, method: str, url: Any, *args: Any, **kwargs: Any) -> Any:
        return requests_request(self, method, target(url), *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "get", redirected_get)
    monkeypatch.setattr(aiohttp.ClientSession, "post", redirected_post)
    monkeypatch.setattr(requests.Session, "request", redirected_requests)
