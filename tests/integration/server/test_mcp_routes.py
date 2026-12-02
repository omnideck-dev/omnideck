"""Internal Slack registration is user supplied; protocol policy is pinned."""

import asyncio
from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.catalog_entries import EVERY_INTEGRATION
from tests.integration.mcp_protocol.fixtures import authorization_server
from tests.integration.server.mcp_provider_traffic import METADATA_PATH, provider_traffic
from tests.unit.server.support import FakeSupervisor

MCP = "/api/integrations/mcp"
CALLBACK = f"{MCP}/oauth/callback"
SECRETS = ("fixture-access", "fixture-refresh")
SLACK_MCP = EVERY_INTEGRATION["slack"]
CUSTOM_MCP = EVERY_INTEGRATION["mcp"]
SLACK_MCP_SCOPES = SLACK_MCP.mcp_preset.scopes


@pytest.fixture
async def oauth():
    async with authorization_server() as state:
        state["mcp"] = True
        yield state


@pytest.fixture
def slack(oauth):
    """The local fixture answers as Slack's MCP server and authorization server."""
    oauth["preregistered"] = True
    with provider_traffic(oauth, host="mcp.slack.com") as traffic:
        yield traffic


@pytest.fixture
def server(start_server):
    async def start(supervisor=None, external_url="http://localhost:9000"):
        return await start_server(
            supervisor=supervisor or FakeSupervisor(),
            integration_catalog={"slack": SLACK_MCP, "mcp": CUSTOM_MCP},
            external_url=external_url,
        )
    return start


def authorization(attempt: dict) -> tuple[str, dict[str, list[str]]]:
    url = urlsplit(attempt["authorize_url"])
    return f"{url.scheme}://{url.netloc}{url.path}", parse_qs(url.query)


async def outcome(client, attempt) -> dict:
    async with asyncio.timeout(15):
        while True:
            status = await (await client.get(f"{MCP}/oauth/status/{attempt['state']}")).json()
            if status["status"] not in {"pending", "committing"}:
                return status
            await asyncio.sleep(0.01)


async def test_slack_setup_uses_organization_client_id(server, oauth, slack):
    http = await server()
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "slack", "label": "Work Slack", "client_id": "123.456"})
    assert response.status == 200
    authorize, query = authorization(await response.json())
    assert authorize == "https://mcp.slack.com/authorize"
    assert query["client_id"] == ["123.456"]
    assert query["scope"] == [" ".join(SLACK_MCP_SCOPES)]
    assert query["resource"] == ["https://mcp.slack.com/mcp"]
    assert {request.host for request in slack.requests} == {"mcp.slack.com"}
    assert slack.to(METADATA_PATH) and slack.to("/register") == []
    assert oauth["registrations"] == 0
    settings = await (await http.get(f"{MCP}/connection-settings?slug=slack")).json()
    assert query["redirect_uri"] == [settings["redirect_uri"]]
    manifest = settings["manifest"]
    assert manifest["oauth_config"] == {
        "redirect_urls": [settings["redirect_uri"]], "pkce_enabled": True,
        "scopes": {"user": list(SLACK_MCP_SCOPES)},
    }
    assert manifest["settings"]["token_rotation_enabled"] is True
    assert manifest["settings"]["is_mcp_enabled"] is True
    assert "client_secret" not in str(settings)
    assert "client_id" not in settings


async def test_integration_without_a_manifest_builder_gets_no_manifest(server):
    http = await server()
    settings = await (await http.get(f"{MCP}/connection-settings?slug=mcp")).json()
    assert settings == {"redirect_uri": "http://localhost:9000/api/integrations/mcp/oauth/callback"}


async def test_setup_pins_the_preset_of_the_given_entry(start_server, oauth):
    preset = replace(
        SLACK_MCP.mcp_preset,
        endpoint="https://mcp.example.com/mcp", issuer="https://mcp.example.com", scopes=("read", "write"),
        client_id_pattern=r"ex-[0-9]+", client_id_help="Enter your Example client ID.", manifest=None,
    )
    entry = replace(CUSTOM_MCP, slug="example", title="Example", mcp_preset=preset)
    oauth["preregistered"] = True
    with provider_traffic(oauth, host="mcp.example.com") as traffic:
        http = await start_server(
            supervisor=FakeSupervisor(), integration_catalog={"example": entry}, external_url="http://llm1:9094",
        )
        rejected = await http.post(f"{MCP}/oauth/start", json={"slug": "example", "label": "Work", "client_id": "123.456"})
        assert (await rejected.json())["error"]["message"] == "Enter your Example client ID."
        assert traffic.requests == []
        response = await http.post(f"{MCP}/oauth/start", json={"slug": "example", "label": "Work", "client_id": "ex-7"})
        assert response.status == 200
        authorize, query = authorization(await response.json())
    assert authorize == "https://mcp.example.com/authorize"
    assert query["client_id"] == ["ex-7"]
    assert query["scope"] == ["read write"]
    assert query["resource"] == ["https://mcp.example.com/mcp"]
    assert query["redirect_uri"] == ["http://llm1:9094/api/integrations/mcp/oauth/callback"]
    assert {request.host for request in traffic.requests} == {"mcp.example.com"}


def test_slack_scope_policy_covers_the_reviewed_mcp_catalog():
    """An independent list: copying the production constant would not catch the old two-scope preset."""
    assert set(SLACK_MCP_SCOPES) == {
        "canvases:read", "canvases:write", "channels:history", "channels:read", "channels:write",
        "chat:write", "emoji:read", "files:read", "files:write",
        "groups:history", "groups:read", "groups:write", "im:history", "im:read", "im:write",
        "lists:read", "lists:write", "mpim:history", "mpim:read", "mpim:write",
        "reactions:read", "reactions:write", "search:read.files", "search:read.im", "search:read.mpim",
        "search:read.private", "search:read.public", "search:read.users", "users:read", "users:read.email",
    }
    assert len(SLACK_MCP_SCOPES) == len(set(SLACK_MCP_SCOPES))


async def test_slack_reconnect_uses_full_preset_without_changing_grants(server, oauth, slack):
    supervisor = FakeSupervisor(list={
        "connections": [{"id": "slack_existing", "slug": "slack", "operation_grants": ["mcp.slack_read_channel"]}],
    }, reconnect={"id": "slack_existing"})
    http = await server(supervisor=supervisor)
    response = await http.post(f"{MCP}/oauth/start", json={
        "slug": "slack", "label": "Work Slack", "reconnect_id": "slack_existing", "client_id": "123.456",
    })
    assert response.status == 200
    attempt = await response.json()
    _authorize, query = authorization(attempt)
    assert query["scope"] == [" ".join(SLACK_MCP_SCOPES)]
    oauth["authorization"] = query
    callback = await http.get(CALLBACK, headers={"Host": "localhost:9000"}, params={
        "code": "fixture-code", "state": query["state"][0], "iss": "https://mcp.slack.com",
    })
    assert callback.status == 200
    status = await outcome(http, attempt)
    assert status["status"] == "success", status
    assert status["integration_id"] == "slack_existing"
    assert [verb for verb, _args in supervisor.calls] == ["list", "reconnect"]
    reconnect = supervisor.calls[1][1]
    assert reconnect["id"] == "slack_existing"
    assert "operation_grants" not in reconnect
    assert oauth["exchanges"] == 1


@pytest.mark.parametrize("field,value", [
    ("client_secret", "not-accepted"), ("endpoint", "https://other.test/mcp"),
    ("issuer", "https://other.test"), ("scopes", "chat:write"),
])
async def test_browser_cannot_override_slack_registration(server, slack, field, value):
    http = await server()
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "slack", "label": "Work", field: value})
    assert response.status == 400
    assert slack.requests == []


@pytest.mark.parametrize("client_id", ["", "xoxb-not-a-client-id", "https://wrong.test", "12.34\n56", "abc.def"])
async def test_missing_or_invalid_client_id_cannot_fall_back_to_shared_registration(server, slack, client_id):
    http = await server()
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "slack", "label": "Work", "client_id": client_id})
    assert response.status == 400
    assert "Client ID" in (await response.json())["error"]["message"]
    assert slack.requests == []


async def test_reconnect_settings_come_from_supervisor(server):
    supervisor = FakeSupervisor(mcp_setup_settings={
        "endpoint": "https://mcp.slack.com/mcp", "client_id": "123.456", "issuer": "https://mcp.slack.com",
    })
    http = await server(supervisor=supervisor)
    response = await http.get(f"{MCP}/connection-settings?connection_id=slack_existing")
    assert response.status == 200
    assert (await response.json())["connection"]["client_id"] == "123.456"
    assert supervisor.calls == [("mcp_setup_settings", {"id": "slack_existing"})]


async def test_reconnect_settings_failure_is_not_a_silent_reset(server):
    http = await server(supervisor=FakeSupervisor(mcp_setup_settings=RuntimeError("secret details")))
    response = await http.get(f"{MCP}/connection-settings?connection_id=slack_existing")
    assert response.status >= 400
    assert "secret details" not in await response.text()


@pytest.mark.parametrize("origin", ["http://llm1:9094", "https://llm1.example.ts.net"])
async def test_configured_remote_callback_completes_setup_and_rejects_wrong_host_and_replay(server, oauth, origin):
    redirect_uri = origin + "/api/integrations/mcp/oauth/callback"
    supervisor = FakeSupervisor(add={"id": "saved"})
    http = await server(supervisor=supervisor, external_url=origin)
    # A proxy's forwarded headers or an arbitrary Host cannot select the redirect.
    headers ={"Host": "other.example", "X-Forwarded-Host": "other.example", "X-Forwarded-Proto": "http"}
    settings = await (await http.get(f"{MCP}/connection-settings?slug=slack", headers=headers)).json()
    assert settings["redirect_uri"] == redirect_uri
    assert settings["manifest"]["oauth_config"]["redirect_urls"] == [redirect_uri]
    started = await http.post(f"{MCP}/oauth/start", headers=headers, json={
        "slug": "mcp", "label": "Remote", "endpoint": oauth["endpoint"],
    })
    assert started.status == 200
    attempt = await started.json()
    _authorize, query = authorization(attempt)
    assert query["redirect_uri"] == [redirect_uri]
    oauth["authorization"] = query
    path = urlsplit(redirect_uri).path
    params = {"state": query["state"][0], "code": "fixture-code", "iss": oauth["origin"]}
    assert (await http.get(path, params=params, headers=headers)).status == 400
    public_host = {"Host": urlsplit(origin).netloc}
    assert (await http.get(path, params={**params, "state": "wrong"}, headers=public_host)).status == 410
    assert (await http.get(path, params=params, headers=public_host)).status == 200
    status = await outcome(http, attempt)
    assert status["status"] == "success" and status["integration_id"] == "saved"
    assert not any(secret in str(status) for secret in SECRETS)
    assert [verb for verb, _args in supervisor.calls] == ["add"]
    assert oauth["exchanges"] == 1
    assert (await http.get(path, params=params, headers=public_host)).status == 410
