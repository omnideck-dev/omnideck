"""The browser-facing MCP sign-in callback, over real HTTP to the app."""

import asyncio
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from tests.catalog_entries import EVERY_INTEGRATION

from tests.integration.mcp_protocol.fixtures import authorization_server
from tests.integration.server.mcp_provider_traffic import provider_traffic
from tests.unit.server.support import FakeSupervisor

MCP = "/api/integrations/mcp"
CALLBACK = f"{MCP}/oauth/callback"
PUBLIC = {"Host": "localhost:9000"}
STATE = "<state>"
ISS = "<iss>"


@pytest.fixture
async def oauth():
    async with authorization_server() as state:
        state["mcp"] = True
        yield state


@pytest.fixture
def traffic(oauth):
    with provider_traffic(oauth) as recorded:
        yield recorded


@pytest.fixture
def server(start_server, oauth, traffic):
    async def start():
        client = await start_server(
            supervisor=FakeSupervisor(add={"id": "saved"}),
            integration_catalog={"mcp": EVERY_INTEGRATION["mcp"]}, external_url="http://localhost:9000",
        )
        response = await client.post(f"{MCP}/oauth/start", json={
            "slug": "mcp", "label": "Remote", "endpoint": oauth["endpoint"],
        })
        assert response.status == 200
        attempt = await response.json()
        if attempt["authorize_url"]:
            oauth["authorization"] = parse_qs(urlsplit(attempt["authorize_url"]).query)
        state = oauth["authorization"]["state"][0] if oauth["authorization"] else None
        return SimpleNamespace(client=client, attempt=attempt, state=state, iss=oauth["origin"], traffic=traffic)

    return start


def fill(params, h):
    """Swap the placeholders for this attempt's real OAuth state and issuer."""
    pairs = params.items() if isinstance(params, dict) else params
    return [(key, {STATE: h.state, ISS: h.iss}.get(value, value)) for key, value in pairs]


async def callback(h, params, headers=PUBLIC):
    return await h.client.get(CALLBACK, params=fill(params, h), headers=headers)


async def outcome(h) -> dict:
    async with asyncio.timeout(15):
        while True:
            status = await (await h.client.get(f"{MCP}/oauth/status/{h.attempt['state']}")).json()
            if status["status"] not in {"pending", "committing"}:
                return status
            await asyncio.sleep(0.01)


async def test_callback_is_single_use_and_does_not_echo_the_query(server):
    h = await server()
    params = {"code": "fixture-code", "state": STATE, "iss": ISS}
    response = await callback(h, params)
    assert response.status == 200
    body = await response.text()
    assert "received" in body and "connected" not in body
    assert "fixture-code" not in body and h.state not in body
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert (await outcome(h))["status"] == "success"
    assert h.traffic.token_codes() == ["fixture-code"]
    assert (await callback(h, params)).status == 410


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
    h = await server()
    assert (await callback(h, params)).status in (400, 410)
    assert (await callback(h, {"code": "fixture-code", "state": STATE, "iss": ISS})).status == 200
    assert (await outcome(h))["status"] == "success"
    assert h.traffic.token_codes() == ["fixture-code"]


@pytest.mark.parametrize("error,message,status", [
    ("access_denied", "Sign-in was declined.", "denied"),
    ("upstream-error-with-private-details", "The provider could not complete sign-in.", "error"),
])
async def test_provider_error_is_sanitized_and_terminal(server, error, message, status):
    h = await server()
    response = await callback(h, {"error": error, "error_description": "private description <script>", "state": STATE})
    assert response.status == 200
    body = await response.text()
    assert message in body and "private" not in body and h.state not in body
    result = await outcome(h)
    assert result["status"] == status
    assert "private" not in str(result)
    assert (await callback(h, {"code": "late", "state": STATE, "iss": ISS})).status == 410
    assert h.traffic.to("/token") == []


@pytest.mark.parametrize("receive_first", [False, True])
async def test_cancel_before_and_after_browser_response(server, receive_first):
    h = await server()
    if receive_first:
        await callback(h, {"code": "discard", "state": STATE, "iss": ISS})
    await h.client.delete(f"{MCP}/oauth/status/{h.attempt['state']}")
    assert (await callback(h, {"code": "late", "state": STATE, "iss": ISS})).status == 410
    assert "late" not in h.traffic.token_codes()


async def test_wrong_host_and_non_get_do_not_consume_callback(server):
    h = await server()
    params = {"code": "fixture-code", "state": STATE, "iss": ISS}
    assert (await callback(h, params, {"Host": "attacker.example", "Forwarded": "host=localhost"})).status == 400
    assert (await h.client.post(CALLBACK, params=fill(params, h), headers=PUBLIC)).status == 405
    assert (await h.client.head(CALLBACK, params=fill(params, h), headers=PUBLIC)).status == 405
    assert (await callback(h, params)).status == 200
    assert (await outcome(h))["status"] == "success"
    assert h.traffic.token_codes() == ["fixture-code"]


async def test_concurrent_callbacks_only_accept_one(server):
    h = await server()
    responses = await asyncio.gather(*[callback(h, {"code": code, "state": STATE, "iss": ISS}) for code in ("one", "two")])
    assert sorted(response.status for response in responses) == [200, 410]
    await outcome(h)
    assert h.traffic.token_codes() in (["one"], ["two"])


@pytest.mark.parametrize("extra", [
    {"state": "short"},
    {"redirect_uri": "https://attacker.example/callback"},
    {"code_challenge_method": "plain"}, {"code_challenge": ""},
    {"response_type": "token"},
])
async def test_invalid_sdk_handoff_fails_the_attempt(server, oauth, traffic, extra):
    """The authorization server's own authorize address smuggles a second copy of a sign-in parameter."""
    traffic.metadata_changes["authorization_endpoint"] = (
        oauth["origin"] + "/authorize?" + urlencode({**extra, "response_type": extra.get("response_type", "code")}) + "&_"
    )
    h = await server()
    assert h.attempt["status"] == "error"
    assert h.attempt["authorize_url"] is None
    assert traffic.to("/token") == []


async def test_callback_preserves_encoded_code_without_double_decoding(server):
    h = await server()
    code = "code+percent%2B/equals="
    assert (await callback(h, {"code": code, "state": STATE, "iss": ISS})).status == 200
    await outcome(h)
    assert h.traffic.token_codes() == [code]
