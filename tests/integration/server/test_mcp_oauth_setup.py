"""MCP sign-in over the app's HTTP routes with the real adapter, supervisor, vault and broker."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from mcp.server import MCPServer

from brokering import call_broker, call_supervisor
from supervisor import Supervisor
from brokering import SLACK_MCP_SCOPES, build_integration_catalog

from tests.integration.brokering.mcp.fixtures import authorization_server
from tests.integration.brokering.mcp.test_sdk_transport import serve_sdk
from tests.unit.server.support import FakeSupervisor

MCP = "/api/integrations/mcp"
CALLBACK = f"{MCP}/oauth/callback"
PUBLIC = {"Host": "localhost:9000"}
SECRETS = ("fixture-access", "fixture-refresh")


@pytest.fixture(autouse=True)
def external_url(monkeypatch):
    monkeypatch.setenv("OMNIDECK_EXTERNAL_URL", "http://localhost:9000")


@pytest.fixture
async def oauth():
    async with authorization_server() as state:
        state["mcp"] = True
        yield state


@pytest.fixture
def app(start_server, tmp_path_factory):
    @asynccontextmanager
    async def start():
        # Short paths keep Unix socket names below the platform's length limit.
        root = tmp_path_factory.mktemp("mcp")
        catalog = build_integration_catalog()
        supervisor = Supervisor(
            vault_dir=root / "vault", app_sock_path=root / "app.sock", sockets_dir=root / "s",
            host_paths={},
            catalog={"mcp": catalog["mcp"]},
        )

        async def ask(verb, args):
            return await call_supervisor(verb, args, app_sock_path=supervisor.app_sock_path)

        await supervisor.start()
        try:
            client = await start_server(supervisor=ask, integration_catalog=lambda: catalog)
            yield SimpleNamespace(client=client, supervisor=supervisor, ask=ask)
        finally:
            await supervisor.stop()

    return start


async def start(client, **settings) -> dict:
    response = await client.post(f"{MCP}/oauth/start", json={"slug": "mcp", "label": "Fixture", **settings})
    assert response.status == 200, await response.text()
    return await response.json()


async def outcome(client, attempt) -> dict:
    async with asyncio.timeout(15):
        while True:
            status = await (await client.get(f"{MCP}/oauth/status/{attempt['state']}")).json()
            if status["status"] not in {"pending", "committing"}:
                return status
            await asyncio.sleep(0.01)


async def consent(client, oauth, attempt) -> dict:
    """Approve in the provider, then let the browser follow the redirect to the app."""
    oauth["authorization"] = parse_qs(urlsplit(attempt["authorize_url"]).query)
    response = await client.get(CALLBACK, headers=PUBLIC, params={
        "code": "fixture-code", "state": oauth["authorization"]["state"][0], "iss": oauth["origin"],
    })
    assert response.status == 200
    return await outcome(client, attempt)


def vault_text(supervisor) -> str:
    return "".join(
        path.read_bytes().decode(errors="replace") for path in supervisor.vault_dir.rglob("*") if path.is_file()
    )


@pytest.mark.parametrize("registration", ["dynamic", "scoped", "preregistered"])
async def test_browser_callback_setup_then_reconnect(app, oauth, registration):
    settings = {"endpoint": oauth["endpoint"], "scopes": ""}
    if registration == "scoped":
        settings["scopes"] = "tools.read"
    if registration == "preregistered":
        # Slack's shape: an organization-registered client, a pinned issuer and the full scope set.
        oauth["preregistered"] = True
        oauth["auth_methods"] = ["client_secret_post"]
        settings.update(client_id="preregistered-fixture", issuer=oauth["origin"], scopes=" ".join(SLACK_MCP_SCOPES))
    async with app() as h:
        attempt = await start(h.client, **settings)
        assert parse_qs(urlsplit(attempt["authorize_url"]).query)["code_challenge_method"] == ["S256"]
        status = await consent(h.client, oauth, attempt)
        assert status["status"] == "success", status
        assert oauth["authorization"]["scope"] == [settings["scopes"] or "tools"]
        if registration == "preregistered":
            assert oauth["registrations"] == 0
        connection_id = status["integration_id"]
        [record] = (await h.ask("list", {}))["connections"]
        assert record["id"] == connection_id
        assert record["operation_grants"] == []
        assert record["available_operation_ids"] == ["mcp.read_value", "mcp.write_value"]
        assert not any(secret in str(record) or secret in str(status) for secret in SECRETS)
        assert not any(secret in vault_text(h.supervisor) for secret in SECRETS)

        saved = await (await h.client.get(f"{MCP}/connection-settings", params={"connection_id": connection_id})).json()
        assert saved["connection"] == {
            "endpoint": oauth["endpoint"], "issuer": oauth["origin"],
            "client_id": "preregistered-fixture" if registration == "preregistered" else "fixture-client",
            "scopes": settings["scopes"],
        }
        granted = await h.client.patch(f"/api/integrations/{connection_id}", json={"operation_grants": ["mcp.read_value"]})
        assert granted.status == 200, await granted.text()

        # Reconnect from the saved settings. New tools never become grants.
        oauth["tools"].append("new_tool")
        attempt = await start(h.client, **saved["connection"], reconnect_id=connection_id)
        status = await consent(h.client, oauth, attempt)
        assert status["status"] == "success", status
        assert status["integration_id"] == connection_id
        assert oauth["authorization"]["scope"] == [settings["scopes"] or "tools"]
        [record] = (await h.ask("list", {}))["connections"]
        assert record["operation_grants"] == ["mcp.read_value"]
        assert "mcp.new_tool" in record["available_operation_ids"]
        result = await call_broker(connection_id, "mcp.read_value", {}, app_sock_path=h.supervisor.app_sock_path)
        assert result["content"][0]["text"] == "fixture value"


@pytest.mark.parametrize("outcome_name", ["denied", "cancelled"])
async def test_denied_or_cancelled_consent_never_commits(start_server, oauth, outcome_name):
    supervisor = FakeSupervisor()
    catalog = build_integration_catalog()
    client = await start_server(supervisor=supervisor, integration_catalog=lambda: catalog)
    attempt = await start(client, endpoint=oauth["endpoint"])
    if outcome_name == "cancelled":
        cancelled = await client.delete(f"{MCP}/oauth/status/{attempt['state']}")
        assert (await cancelled.json())["status"] == "cancelled"
        status = await outcome(client, attempt)
    else:
        oauth_state = parse_qs(urlsplit(attempt["authorize_url"]).query)["state"][0]
        response = await client.get(CALLBACK, headers=PUBLIC, params={
            "state": oauth_state, "error": "access_denied", "error_description": "private-provider-detail",
        })
        assert "private-provider-detail" not in await response.text()
        status = await outcome(client, attempt)
    assert status["status"] == outcome_name, status
    assert "private-provider-detail" not in str(status)
    assert supervisor.calls == []


async def test_local_mcp_server_without_oauth_connects_without_a_browser(app, monkeypatch):
    monkeypatch.delenv("OMNIDECK_ENABLE_TEST_INTEGRATIONS", raising=False)
    server = MCPServer("Local unauthenticated fixture")

    @server.tool()
    def local_status() -> str:
        """Return the local service status."""
        return "ready"

    async with serve_sdk(server) as endpoint, app() as h:
        attempt = await start(h.client, endpoint=endpoint)
        assert not attempt["authorize_url"]
        status = await outcome(h.client, attempt)
        assert status["status"] == "success", status
        [record] = (await h.ask("list", {}))["connections"]
        assert record["available_operation_ids"] == ["mcp.local_status"]
        granted = await h.client.patch(f"/api/integrations/{record['id']}", json={"operation_grants": ["mcp.local_status"]})
        assert granted.status == 200, await granted.text()
        result = await call_broker(record["id"], "mcp.local_status", {}, app_sock_path=h.supervisor.app_sock_path)
        assert result["content"][0]["text"] == "ready"


def too_many_tools() -> MCPServer:
    server = MCPServer("too many tools fixture")

    def read() -> str:
        """Read a fixture value."""
        return "ok"

    for index in range(501):
        server.tool(name=f"read_{index}")(read)
    return server


def oversized_catalog() -> MCPServer:
    server = MCPServer("oversized catalog fixture")

    def read() -> str:
        return "ok"

    server.tool(name="read", description="x" * (1024 * 1024))(read)
    return server


@pytest.mark.parametrize("build,code,detail", [
    (too_many_tools, "MCP_TOOL_COUNT_LIMIT", "500 tools"),
    (oversized_catalog, "MCP_CATALOG_SIZE_LIMIT", "1 MiB limit"),
])
async def test_discovery_limit_reaches_setup_status_without_commit(start_server, build, code, detail):
    supervisor = FakeSupervisor()
    catalog = build_integration_catalog()
    client = await start_server(supervisor=supervisor, integration_catalog=lambda: catalog)
    async with serve_sdk(build()) as endpoint:
        attempt = await start(client, endpoint=endpoint)
        status = await outcome(client, attempt)
    assert status["status"] == "error", status
    assert status["error"]["code"] == code
    assert detail in status["error"]["message"]
    assert supervisor.calls == []


async def test_unknown_setup_error_is_sanitized(start_server):
    def failing_adapter(_settings):
        async def prepare(_browser):
            raise ValueError("secret token")

        return SimpleNamespace(prepare=prepare)

    supervisor = FakeSupervisor()
    catalog = build_integration_catalog()
    client = await start_server(
        supervisor=supervisor, mcp_oauth_adapter=failing_adapter, integration_catalog=lambda: catalog,
    )
    attempt = await start(client, endpoint="https://provider.example/mcp")
    status = await outcome(client, attempt)
    assert status["status"] == "error", status
    assert status["error"]["code"] == "AUTH"
    assert "secret" not in str(status)
    assert supervisor.calls == []
