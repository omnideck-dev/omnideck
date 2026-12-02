"""The HTTP broker process against a local upstream server."""

from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from tests.integration.broker_runtime.broker_process import BrokerProcess, running_broker, start_broker

MODULE = "brokers._http_broker"
REQUEST = "http.request"


async def echo(request: web.Request) -> web.Response:
    return web.json_response({
        "method": request.method,
        "path": request.path,
        "query": [[key, value] for key, value in request.query.items()],
        "headers": dict(request.headers),
        "body": (await request.read()).decode("latin-1"),
    })


async def binary(_request: web.Request) -> web.Response:
    return web.Response(body=b"\x89PNG\x00\x01", content_type="image/png")


async def large(request: web.Request) -> web.StreamResponse:
    response = web.StreamResponse(headers={"Content-Type": "application/json"})
    await response.prepare(request)
    await response.write(b'{"data": "' + b"x" * (40 * 1024))
    await asyncio.sleep(0.2)
    await response.write(b"x" * (40 * 1024) + b'"}')
    await response.write_eof()
    return response


async def text(_request: web.Request) -> web.Response:
    return web.Response(text="hello", content_type="text/plain")


async def redirect(_request: web.Request) -> web.Response:
    return web.Response(status=302, headers={"Location": "https://elsewhere.invalid/"})


async def cookie(_request: web.Request) -> web.Response:
    response = web.json_response({"ok": True})
    response.set_cookie("session", "value")
    return response


@asynccontextmanager
async def upstream() -> AsyncIterator[str]:
    app = web.Application()
    app.router.add_get("/binary", binary)
    app.router.add_get("/large", large)
    app.router.add_get("/text", text)
    app.router.add_get("/redirect", redirect)
    app.router.add_get("/cookie", cookie)
    app.router.add_route("*", "/{tail:.*}", echo)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    try:
        yield str(server.make_url("/api/"))
    finally:
        await server.close()


@asynccontextmanager
async def http_broker(tmp_path: Path, base_url: str, **env: str) -> AsyncIterator[BrokerProcess]:
    async with running_broker(MODULE, tmp_path, grants=[REQUEST], env={
        "BASE_URL": base_url, "TOKEN": "tok-123", "DOWNLOADS_DIR": str(tmp_path / "downloads"), **env,
    }) as broker:
        yield broker


async def request(broker: BrokerProcess, **args: object) -> dict:
    return await broker.call(REQUEST, {"method": "GET", "path": "items", **args})


async def test_request_resolves_against_base_and_carries_the_integration_token(tmp_path: Path) -> None:
    async with upstream() as base, http_broker(tmp_path, base) as broker:
        response = await request(
            broker, method="get", path="items/1",
            query={"tag": ["a", "b"], "page": "2"},
            headers={"Authorization": "Bearer agent", "X-Api-Key": "agent", "Cookie": "c=1", "X-Trace": "t"},
        )
    result = response["result"]
    echoed = json.loads(result["body"])
    assert result["status"] == 200
    assert result["body_path"] is None
    assert echoed["method"] == "GET"
    assert echoed["path"] == "/api/items/1"
    assert echoed["query"] == [["tag", "a"], ["tag", "b"], ["page", "2"]]
    assert echoed["headers"]["Authorization"] == "Bearer tok-123"
    assert echoed["headers"]["X-Trace"] == "t"
    assert "X-Api-Key" not in echoed["headers"]
    assert "Cookie" not in echoed["headers"]


async def test_custom_auth_header_name_and_template(tmp_path: Path) -> None:
    async with upstream() as base, http_broker(
        tmp_path, base, AUTH_HEADER_NAME="X-Api-Key", AUTH_HEADER_TEMPLATE="Key {token}",
    ) as broker:
        response = await request(broker, headers={"X-API-KEY": "agent"})
    headers = json.loads(response["result"]["body"])["headers"]
    assert headers["X-Api-Key"] == "Key tok-123"
    assert "Authorization" not in headers


@pytest.mark.parametrize("path", [
    "https://evil.example/steal",
    "//evil.example/steal",
    "http://127.0.0.1:1/other-port",
])
async def test_paths_off_the_base_host_are_rejected(tmp_path: Path, path: str) -> None:
    async with upstream() as base, http_broker(tmp_path, base) as broker:
        response = await request(broker, path=path)
    assert response["error"]["code"] == "BAD_REQUEST"
    assert "off the integration's base URL" in response["error"]["message"]


async def test_scheme_downgrade_is_rejected(tmp_path: Path) -> None:
    async with upstream() as base, http_broker(tmp_path, base.replace("http://", "https://")) as broker:
        response = await request(broker, path=base + "items")
    assert response["error"]["code"] == "BAD_REQUEST"


@pytest.mark.parametrize("args,body,content_type", [
    ({"method": "POST", "body": {"a": 1}}, '{"a":1}', "application/json"),
    ({"method": "POST", "body": "plain"}, "plain", "text/plain; charset=utf-8"),
    ({"method": "PUT", "body": "x", "headers": {"Content-Type": "application/merge-patch+json"}},
     "x", "application/merge-patch+json"),
    ({"method": "POST", "body_b64": base64.b64encode(b"\x00\x01").decode()}, "\x00\x01", "application/octet-stream"),
    ({"method": "POST", "body_b64": base64.b64encode(b"img").decode(), "body_content_type": "image/png"},
     "img", "image/png"),
])
async def test_request_bodies_are_encoded_with_default_or_supplied_content_type(
    tmp_path: Path, args: dict, body: str, content_type: str,
) -> None:
    async with upstream() as base, http_broker(tmp_path, base) as broker:
        response = await request(broker, **args)
    echoed = json.loads(response["result"]["body"])
    assert echoed["body"] == body
    assert echoed["headers"]["Content-Type"] == content_type


@pytest.mark.parametrize("args,message", [
    ({"method": "TRACE"}, "not supported"),
    ({"method": ""}, "'method' required"),
    ({"path": ""}, "'path' required"),
    ({"method": "POST", "body": "a", "body_b64": "YQ=="}, "mutually exclusive"),
    ({"method": "POST", "body_b64": "not base64!"}, "not valid base64"),
    ({"method": "POST", "body": 3}, "'body' must be"),
    ({"query": "a=b"}, "'query' must be an object"),
])
async def test_invalid_requests_are_rejected_before_any_upstream_call(
    tmp_path: Path, args: dict, message: str,
) -> None:
    async with upstream() as base, http_broker(tmp_path, base) as broker:
        response = await request(broker, **args)
    assert response["error"]["code"] == "BAD_REQUEST"
    assert message in response["error"]["message"]


@pytest.mark.parametrize("path,suffix,size", [
    ("binary", ".png", 6),
    pytest.param("large", ".json", None, marks=pytest.mark.xfail(
        strict=True, reason="a single content.read(n) returns only the buffered part of a large body",
    )),
])
async def test_binary_and_large_responses_spill_to_downloads(
    tmp_path: Path, path: str, suffix: str, size: int | None,
) -> None:
    async with upstream() as base, http_broker(tmp_path, base) as broker:
        result = (await request(broker, path=f"/{path}"))["result"]
    assert result["body"] is None
    spilled = Path(result["body_path"])
    assert spilled.parent == tmp_path / "downloads"
    assert spilled.suffix == suffix
    assert spilled.stat().st_size == result["size"]
    if size is not None:
        assert result["size"] == size


async def test_redirects_and_cookies_are_returned_not_followed(tmp_path: Path) -> None:
    async with upstream() as base, http_broker(tmp_path, base) as broker:
        redirected = (await request(broker, path="/redirect"))["result"]
        cookied = (await request(broker, path="/cookie"))["result"]
        texted = (await request(broker, path="/text"))["result"]
    assert redirected["status"] == 302
    assert redirected["headers"]["Location"] == "https://elsewhere.invalid/"
    assert not any(name.lower() == "set-cookie" for name in cookied["headers"])
    assert texted["body"] == "hello"


async def test_unreachable_upstream_maps_to_upstream_error(tmp_path: Path) -> None:
    async with upstream() as base:
        pass
    async with http_broker(tmp_path, base) as broker:
        response = await request(broker)
    assert response["error"]["code"] == "UPSTREAM_ERROR"


@pytest.mark.parametrize("env", [
    {"BASE_URL": "ftp://example.com/"},
    {"BASE_URL": "https://user:pass@example.com/"},
    {"AUTH_HEADER_NAME": "Bad Header"},
])
async def test_invalid_configuration_stops_startup(tmp_path: Path, env: dict[str, str]) -> None:
    with pytest.raises(RuntimeError, match="code 1"):
        await start_broker(MODULE, tmp_path, grants=[REQUEST], env={
            "BASE_URL": "https://example.com/", "TOKEN": "t", "DOWNLOADS_DIR": str(tmp_path), **env,
        })
