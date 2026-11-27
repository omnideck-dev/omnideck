"""The browser-facing MCP sign-in callback, over real HTTP to the app."""

import asyncio
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from brokering import build_integration_catalog

from tests.unit.server.support import FakeSupervisor

MCP = "/api/integrations/mcp"
CALLBACK = f"{MCP}/oauth/callback"
PUBLIC = {"Host": "localhost:9000"}
STATE = "fixture-oauth-state-not-a-real-secret-12345"


class Adapter:
    """Presents an authorize URL, then keeps the one browser response it gets."""

    def __init__(self, **overrides) -> None:
        self.overrides = overrides
        self.responses = []

    def __call__(self, _settings: dict):
        async def prepare(browser):
            browser.present("https://auth.example/authorize?" + urlencode({
                "state": STATE, "redirect_uri": browser.receiver.redirect_uri, "response_type": "code",
                "code_challenge_method": "S256", "code_challenge": "fixture-challenge", **self.overrides,
            }))
            self.responses.append(await browser.receiver.wait_for_result())
            return SimpleNamespace(credentials={"access_token": "private"}, operations=())

        return SimpleNamespace(prepare=prepare)


@pytest.fixture
def server(start_server, monkeypatch):
    monkeypatch.setenv("OMNIDECK_EXTERNAL_URL", "http://localhost:9000")

    async def start(adapter=None):
        adapter = adapter or Adapter()
        catalog = build_integration_catalog()
        client = await start_server(
            supervisor=FakeSupervisor(add={"id": "saved"}), mcp_oauth_adapter=adapter,
            integration_catalog=lambda: catalog,
        )
        response = await client.post(f"{MCP}/oauth/start", json={
            "slug": "mcp", "label": "Remote", "endpoint": "https://provider.example/mcp",
        })
        assert response.status == 200
        return client, adapter, await response.json()

    return start


async def callback(client, params, headers=PUBLIC):
    return await client.get(CALLBACK, params=params, headers=headers)


async def outcome(client, attempt) -> dict:
    async with asyncio.timeout(2):
        while True:
            status = await (await client.get(f"{MCP}/oauth/status/{attempt['state']}")).json()
            if status["status"] not in {"pending", "committing"}:
                return status
            await asyncio.sleep(0.01)


async def test_callback_is_single_use_and_does_not_echo_the_query(server):
    client, adapter, attempt = await server()
    params = {"code": "private-fixture-code", "state": STATE, "iss": "https://auth.example"}
    response = await callback(client, params)
    assert response.status == 200
    body = await response.text()
    assert "received" in body and "connected" not in body
    assert "private-fixture-code" not in body and STATE not in body
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert (await outcome(client, attempt))["status"] == "success"
    (result,) = adapter.responses
    assert (result.code, result.state, result.iss) == ("private-fixture-code", STATE, "https://auth.example")
    assert (await callback(client, params)).status == 410


@pytest.mark.parametrize("params", [
    {"code": "code"},
    {"code": "code", "state": "wrong"},
    {"code": "code", "state": "non-ascii-💥"},
    [("code", "code"), ("state", STATE), ("state", STATE)],
    [("code", "code"), ("code", "other"), ("state", STATE)],
    [("code", "code"), ("iss", "one"), ("iss", "two"), ("state", STATE)],
    {"code": "code", "error": "access_denied", "state": STATE},
    {"code": "code", "error": "", "state": STATE},
    {"code": "", "state": STATE},
    {"error": "", "state": STATE},
    {"state": STATE},
    {"code": "code", "state": STATE, "iss": ""},
])
async def test_invalid_callback_does_not_consume_valid_attempt(server, params):
    client, adapter, attempt = await server()
    assert (await callback(client, params)).status in (400, 410)
    assert (await callback(client, {"code": "good", "state": STATE})).status == 200
    await outcome(client, attempt)
    assert adapter.responses[0].code == "good"


@pytest.mark.parametrize("error,message,status", [
    ("access_denied", "Sign-in was declined.", "denied"),
    ("upstream-error-with-private-details", "The provider could not complete sign-in.", "error"),
])
async def test_provider_error_is_sanitized_and_terminal(server, error, message, status):
    client, _adapter, attempt = await server()
    response = await callback(client, {"error": error, "error_description": "private description <script>", "state": STATE})
    assert response.status == 200
    body = await response.text()
    assert message in body and "private" not in body and STATE not in body
    result = await outcome(client, attempt)
    assert result["status"] == status
    assert "private" not in str(result)
    assert (await callback(client, {"code": "late", "state": STATE})).status == 410


@pytest.mark.parametrize("receive_first", [False, True])
async def test_cancel_before_and_after_browser_response(server, receive_first):
    client, _adapter, attempt = await server(Adapter())
    if receive_first:
        await callback(client, {"code": "discard", "state": STATE})
    await client.delete(f"{MCP}/oauth/status/{attempt['state']}")
    assert (await callback(client, {"code": "late", "state": STATE})).status == 410


async def test_wrong_host_and_non_get_do_not_consume_callback(server):
    client, adapter, attempt = await server()
    params = {"code": "code", "state": STATE}
    assert (await callback(client, params, {"Host": "attacker.example", "Forwarded": "host=localhost"})).status == 400
    assert (await client.post(CALLBACK, params=params, headers=PUBLIC)).status == 405
    assert (await client.head(CALLBACK, params=params, headers=PUBLIC)).status == 405
    assert (await callback(client, params)).status == 200
    await outcome(client, attempt)
    assert adapter.responses[0].code == "code"


async def test_concurrent_callbacks_only_accept_one(server):
    client, adapter, attempt = await server()
    responses = await asyncio.gather(*[callback(client, {"code": code, "state": STATE}) for code in ("one", "two")])
    assert sorted(response.status for response in responses) == [200, 410]
    await outcome(client, attempt)
    assert [response.code for response in adapter.responses] in (["one"], ["two"])


@pytest.mark.parametrize("overrides", [
    {"state": ""}, {"state": "short"}, {"state": "é" * 40},
    {"redirect_uri": "https://attacker.example/callback"},
    {"code_challenge_method": "plain"}, {"code_challenge": ""},
    {"response_type": "token"},
])
async def test_invalid_sdk_handoff_fails_the_attempt(server, overrides):
    _client, adapter, attempt = await server(Adapter(**overrides))
    assert attempt["status"] == "error"
    assert attempt["authorize_url"] is None
    assert adapter.responses == []


async def test_callback_preserves_encoded_code_without_double_decoding(server):
    client, adapter, attempt = await server()
    code = "code+percent%2B/equals="
    assert (await callback(client, {"code": code, "state": STATE})).status == 200
    await outcome(client, attempt)
    assert adapter.responses[0].code == code
