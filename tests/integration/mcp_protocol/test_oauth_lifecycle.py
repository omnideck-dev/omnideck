"""OAuth-backed MCP connection through the real supervisor, vault and broker process."""

import json
from pathlib import Path

import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from brokering import CUSTOM_MCP, IntegrationCatalogEntry, IntegrationError, SupervisorError, call_broker, call_supervisor
from mcp_protocol import OAuthStorage, PersistentOAuthProvider, discover, mcp_http_client
from supervisor import Supervisor
from tests.integration.brokering.broker_process import rpc
from tests.integration.mcp_protocol.fixtures import authorization_server as run_authorization_server
from tests.integration.mcp_protocol.test_sdk_oauth import provider_for

SECRETS = ("fixture-access", "fixture-refresh", "rotated-refresh", "renewed")


@pytest.fixture
async def oauth_state():
    async with run_authorization_server() as state:
        state["mcp"] = True
        yield state


async def signed_in_fields(state, scopes=""):
    storage = OAuthStorage()
    original = provider_for(state, storage)
    provider = PersistentOAuthProvider(
        storage=storage, server_url=state["endpoint"], client_metadata=original.context.client_metadata,
        redirect_handler=original.context.redirect_handler, callback_handler=original.context.callback_handler,
    )
    async with httpx2.AsyncClient(auth=provider, trust_env=False) as client:
        assert (await client.get(state["endpoint"])).status_code == 200
    storage.capture_metadata(provider)
    return {
        "endpoint": state["endpoint"], "requested_scopes": scopes,
        "access_token": storage.tokens.access_token, "oauth_state": storage.serialize(),
    }


async def discovered(state):
    async with mcp_http_client(token=state["accepted_access"], resource_endpoint=state["endpoint"]) as http:
        async with Client(streamable_http_client(state["endpoint"], http_client=http), cache=None) as client:
            return [operation.public_dict() for operation in await discover(client)]


def assert_vault_has_no_plaintext_secrets(vault_dir: Path):
    for path in vault_dir.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert not any(secret.encode() in data for secret in SECRETS), path


async def test_select_call_renew_restart_and_remove(oauth_state, tmp_path):
    state = oauth_state
    sup = Supervisor(
        vault_dir=tmp_path / "vault", app_sock_path=tmp_path / "app.sock", sockets_dir=tmp_path / "sockets",
        host_paths={}, catalog={"mcp": IntegrationCatalogEntry("mcp", "MCP", "", "Custom", CUSTOM_MCP.driver)},
    )
    app_sock = sup.app_sock_path

    async def supervisor(verb, args):
        return await call_supervisor(verb, args, app_sock_path=app_sock)

    async def invoke(operation_id):
        return await call_broker(connection_id, operation_id, {}, app_sock_path=app_sock)

    await sup.start()
    try:
        added = await supervisor("add", {
            "kind": "integration", "slug": "mcp", "label": "Fixture", "user_suffix": "fixture",
            "operation_grants": [], "auth_blob": await signed_in_fields(state),
            "discovered_operations": await discovered(state),
        })
        connection_id = added["id"]
        record = (await supervisor("list", {}))["connections"][0]
        assert record["operation_grants"] == []
        assert record["available_operation_ids"] == ["mcp.read_value", "mcp.write_value"]
        assert not any(secret in json.dumps(record) for secret in SECRETS)
        assert_vault_has_no_plaintext_secrets(sup.vault_dir)
        settings = await supervisor("mcp_setup_settings", {"id": connection_id})
        assert settings == {"endpoint": state["endpoint"], "issuer": state["origin"],
                            "client_id": "fixture-client", "scopes": ""}

        denied = await rpc(record["socket"], "mcp.read_value")
        assert denied["error"]["code"] == "PERMISSION_DENIED"
        assert state["calls"] == []
        await supervisor("update", {"id": connection_id, "operation_grants": ["mcp.read_value"]})
        assert (await invoke("mcp.read_value"))["content"][0]["text"] == "fixture value"

        state["accepted_access"] = "renewed-access"
        calls_before = list(state["calls"])
        with pytest.raises(IntegrationError, match="Authorization was renewed"):
            await invoke("mcp.read_value")
        assert state["calls"] == calls_before
        assert state["refreshes"] == 1
        assert (await invoke("mcp.read_value"))["content"]

        await sup.stop()
        state["accepted_access"] = "renewed-on-restart"
        state["tools"].append("new_tool")
        await sup.start()
        assert state["refreshes"] == 2
        restored = (await supervisor("list", {}))["connections"][0]
        assert restored["state"] == "running"
        assert restored["operation_grants"] == ["mcp.read_value"]
        assert (await rpc(restored["socket"], "mcp.new_tool"))["error"]["code"] == "PERMISSION_DENIED"
        assert (await invoke("mcp.read_value"))["content"]
        assert await supervisor("mcp_setup_settings", {"id": connection_id}) == settings
        assert_vault_has_no_plaintext_secrets(sup.vault_dir)

        state["accepted_access"] = "renewal-rejected"
        state["reject_refresh"] = True
        with pytest.raises(IntegrationError, match="could not be renewed"):
            await invoke("mcp.read_value")
        assert state["refreshes"] == 3

        await supervisor("remove", {"id": connection_id})
        assert (await supervisor("list", {}))["connections"] == []
        with pytest.raises(SupervisorError) as removed:
            await supervisor("mcp_setup_settings", {"id": connection_id})
        assert removed.value.code == "NOT_FOUND"
    finally:
        await sup.stop()
