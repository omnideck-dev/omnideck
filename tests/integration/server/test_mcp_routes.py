"""Internal Slack registration is user supplied; protocol policy is pinned."""

from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from brokering import CUSTOM_MCP, SLACK_MCP, IntegrationCatalogEntry, MCPPreset

from tests.unit.server.support import FakeSupervisor

MCP = "/api/integrations/mcp"


class Adapters:
    """Builds fake MCP sign-in adapters and keeps the settings each one got."""

    def __init__(self, code: str = "fixture-code") -> None:
        self.settings: list[dict] = []
        self.code = code

    def __call__(self, settings: dict):
        self.settings.append(dict(settings))

        async def prepare(browser):
            browser.present("https://provider.example/authorize?" + urlencode({
                "state": "fixture-public-origin-oauth-state-123456789",
                "redirect_uri": browser.receiver.redirect_uri, "response_type": "code",
                "code_challenge_method": "S256", "code_challenge": "fixture-challenge",
            }))
            response = await browser.receiver.wait_for_result()
            assert response.code == self.code
            return SimpleNamespace(credentials={"access_token": "private-fixture-token"}, operations=())

        return SimpleNamespace(prepare=prepare)


SLACK_MCP_SCOPES = SLACK_MCP.mcp_preset.scopes


@pytest.fixture
def server(start_server):
    async def start(supervisor=None, adapters=None, external_url="http://localhost:9000"):
        return await start_server(
            supervisor=supervisor or FakeSupervisor(),
            mcp_oauth_adapter=adapters or Adapters(),
            integration_catalog={"slack": SLACK_MCP, "mcp": CUSTOM_MCP},
            external_url=external_url,
        )
    return start


async def test_slack_setup_uses_organization_client_id(server):
    adapters = Adapters()
    http = await server(adapters=adapters)
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "slack", "label": "Work Slack", "client_id": "123.456"})
    assert response.status == 200
    assert adapters.settings == [{
        "slug": "slack", "label": "Work Slack", "client_id": "123.456",
        "endpoint": "https://mcp.slack.com/mcp", "issuer": "https://mcp.slack.com",
        "scopes": " ".join(SLACK_MCP_SCOPES),
    }]
    settings = await (await http.get(f"{MCP}/connection-settings?slug=slack")).json()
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


async def test_setup_pins_the_preset_of_the_given_entry(start_server):
    preset = MCPPreset(
        endpoint="https://mcp.example.com/mcp", issuer="https://mcp.example.com", scopes=("read", "write"),
        client_id_pattern=r"ex-[0-9]+", client_id_help="Enter your Example client ID.",
    )
    entry = IntegrationCatalogEntry("example", "Example", "", "Custom", CUSTOM_MCP.driver, mcp_preset=preset)
    adapters = Adapters()
    http = await start_server(
        supervisor=FakeSupervisor(), mcp_oauth_adapter=adapters,
        integration_catalog={"example": entry}, external_url="http://llm1:9094",
    )
    rejected = await http.post(f"{MCP}/oauth/start", json={"slug": "example", "label": "Work", "client_id": "123.456"})
    assert (await rejected.json())["error"]["message"] == "Enter your Example client ID."
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "example", "label": "Work", "client_id": "ex-7"})
    assert response.status == 200
    assert adapters.settings == [{
        "slug": "example", "label": "Work", "client_id": "ex-7",
        "endpoint": "https://mcp.example.com/mcp", "issuer": "https://mcp.example.com", "scopes": "read write",
    }]


def test_slack_scope_policy_covers_the_reviewed_mcp_catalog():
    # Independent expectation: copying the production constant alone would not
    # catch the original two-scope preset regression.
    assert set(SLACK_MCP_SCOPES) == {
        "canvases:read", "canvases:write", "channels:history", "channels:read", "channels:write",
        "chat:write", "emoji:read", "files:read", "files:write",
        "groups:history", "groups:read", "groups:write", "im:history", "im:read", "im:write",
        "lists:read", "lists:write", "mpim:history", "mpim:read", "mpim:write",
        "reactions:read", "reactions:write", "search:read.files", "search:read.im", "search:read.mpim",
        "search:read.private", "search:read.public", "search:read.users", "users:read", "users:read.email",
    }
    assert len(SLACK_MCP_SCOPES) == len(set(SLACK_MCP_SCOPES))


async def test_slack_reconnect_uses_full_preset_without_changing_grants(server):
    adapters = Adapters()
    supervisor = FakeSupervisor(list={
        "connections": [{"id": "slack_existing", "slug": "slack", "operation_grants": ["mcp.slack_read_channel"]}],
    })
    http = await server(supervisor=supervisor, adapters=adapters)
    response = await http.post(f"{MCP}/oauth/start", json={
        "slug": "slack", "label": "Work Slack", "reconnect_id": "slack_existing", "client_id": "123.456",
    })
    assert response.status == 200
    (settings,) = adapters.settings
    assert settings["reconnect_id"] == "slack_existing"
    assert settings["scopes"] == " ".join(SLACK_MCP_SCOPES)
    assert "operation_grants" not in settings


@pytest.mark.parametrize("field,value", [
    ("client_secret", "not-accepted"), ("endpoint", "https://other.test/mcp"),
    ("issuer", "https://other.test"), ("scopes", "chat:write"),
])
async def test_browser_cannot_override_slack_registration(server, field, value):
    adapters = Adapters()
    http = await server(adapters=adapters)
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "slack", "label": "Work", field: value})
    assert response.status == 400
    assert adapters.settings == []


@pytest.mark.parametrize("client_id", ["", "xoxb-not-a-client-id", "https://wrong.test", "12.34\n56", "abc.def"])
async def test_missing_or_invalid_client_id_cannot_fall_back_to_shared_registration(server, client_id):
    adapters = Adapters()
    http = await server(adapters=adapters)
    response = await http.post(f"{MCP}/oauth/start", json={"slug": "slack", "label": "Work", "client_id": client_id})
    assert response.status == 400
    assert "Client ID" in (await response.json())["error"]["message"]
    assert adapters.settings == []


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
async def test_configured_remote_callback_completes_setup_and_rejects_wrong_host_and_replay(server, origin):
    redirect_uri = origin + "/api/integrations/mcp/oauth/callback"
    supervisor = FakeSupervisor(add={"id": "saved"})
    http = await server(supervisor=supervisor, external_url=origin)
    # A proxy's forwarded headers or an arbitrary Host cannot select the redirect.
    headers = {"Host": "other.example", "X-Forwarded-Host": "other.example", "X-Forwarded-Proto": "http"}
    settings = await (await http.get(f"{MCP}/connection-settings?slug=slack", headers=headers)).json()
    assert settings["redirect_uri"] == redirect_uri
    assert settings["manifest"]["oauth_config"]["redirect_urls"] == [redirect_uri]
    started = await http.post(f"{MCP}/oauth/start", headers=headers, json={
        "slug": "mcp", "label": "Remote", "endpoint": "https://provider.example/mcp",
    })
    assert started.status == 200
    attempt = await started.json()
    state = parse_qs(urlsplit(attempt["authorize_url"]).query)["state"][0]
    path = urlsplit(redirect_uri).path
    params = {"state": state, "code": "fixture-code"}
    assert (await http.get(path, params=params, headers=headers)).status == 400
    public_host = {"Host": urlsplit(origin).netloc}
    assert (await http.get(path, params={**params, "state": "wrong"}, headers=public_host)).status == 410
    assert (await http.get(path, params=params, headers=public_host)).status == 200
    status_url = f"{MCP}/oauth/status/{attempt['state']}"
    for _ in range(200):
        status = await (await http.get(status_url)).json()
        if status["status"] not in {"pending", "committing"}:
            break
    assert status["status"] == "success" and status["integration_id"] == "saved"
    assert "private-fixture-token" not in str(status)
    assert [verb for verb, _args in supervisor.calls] == ["add"]
    assert (await http.get(path, params=params, headers=public_host)).status == 410
