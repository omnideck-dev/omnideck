"""Send the app's MCP sign-in requests to the local OAuth fixture and keep what reached it."""

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from unittest.mock import patch
from urllib.parse import parse_qs

import httpx2

METADATA_PATH = "/.well-known/oauth-authorization-server"


@dataclass(frozen=True)
class ProviderRequest:
    method: str
    host: str
    path: str
    query: dict[str, list[str]]
    form: dict[str, list[str]]


@dataclass
class ProviderTraffic:
    """Every request the fixture answered, and fields to change in its server metadata."""

    requests: list[ProviderRequest] = field(default_factory=list)
    metadata_changes: dict[str, object] = field(default_factory=dict)

    def to(self, path: str) -> list[ProviderRequest]:
        return [request for request in self.requests if request.path == path]

    def token_codes(self) -> list[str]:
        return [request.form["code"][0] for request in self.to("/token") if "code" in request.form]


@contextmanager
def provider_traffic(oauth: dict, host: str | None = None) -> Iterator[ProviderTraffic]:
    """Record the app's requests to the fixture; with ``host``, the fixture answers as ``https://host``."""
    fixture = httpx2.URL(oauth["origin"])
    if host:
        oauth["origin"] = f"https://{host}"
        oauth["endpoint"] = oauth["origin"] + "/mcp"
    traffic = ProviderTraffic()
    resolve = socket.getaddrinfo
    send = httpx2.AsyncHTTPTransport.handle_async_request

    def getaddrinfo(name, *args, **kwargs):
        return resolve("127.0.0.1" if host and name == host else name, *args, **kwargs)

    def reaches_fixture(request: httpx2.Request) -> bool:
        if host and request.extensions.get("sni_hostname") == host:
            return True
        return (request.url.host, request.url.port) == (fixture.host, fixture.port)

    async def handle_async_request(transport, request: httpx2.Request) -> httpx2.Response:
        if not reaches_fixture(request):
            return await send(transport, request)
        body = await request.aread()
        form = parse_qs(body.decode()) if "form-urlencoded" in request.headers.get("Content-Type", "") else {}
        traffic.requests.append(ProviderRequest(
            request.method, request.headers["Host"], request.url.path,
            parse_qs(request.url.query.decode()), form,
        ))
        if host:
            request = httpx2.Request(
                request.method, request.url.copy_with(scheme="http", host=fixture.host, port=fixture.port),
                headers=request.headers, content=body,
                extensions={key: value for key, value in request.extensions.items() if key != "sni_hostname"},
            )
        response = await send(transport, request)
        if request.url.path == METADATA_PATH and traffic.metadata_changes:
            await response.aread()
            metadata = {**response.json(), **traffic.metadata_changes}
            return httpx2.Response(response.status_code, json=metadata, request=request)
        return response

    with (
        patch.object(socket, "getaddrinfo", getaddrinfo),
        patch.object(httpx2.AsyncHTTPTransport, "handle_async_request", handle_async_request),
    ):
        yield traffic
