"""A rejected tool schema keeps its catalog entry and leaves valid siblings usable."""

import json

from brokering import MCP_DRIVER, IntegrationCatalogEntry, call_supervisor, parse_discovered_operations
from supervisor import Supervisor
from integrations import IntegrationConnection, IntegrationService
from tools import connection_tools
from tests.integration.brokering.broker_process import rpc
from tests.integration.brokering.mcp.fixtures import authorization_server
from tests.integration.brokering.mcp.test_oauth_lifecycle import discovered


async def test_rejected_schema_preserves_catalog_and_valid_tools_after_reconnect_and_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("OMNIDECK_ENABLE_TEST_INTEGRATIONS", "1")
    async with authorization_server() as state:
        state["mcp"] = True
        supervisor = Supervisor(
            vault_dir=tmp_path / "vault", app_sock_path=tmp_path / "app.sock",
            sockets_dir=tmp_path / "s", host_paths={},
            catalog={"mcp": IntegrationCatalogEntry("mcp", "MCP", "", "Custom", MCP_DRIVER)},
        )
        auth = {"endpoint": state["endpoint"], "access_token": state["accepted_access"], "oauth_state": ""}

        async def call(verb, args):
            return await call_supervisor(verb, args, app_sock_path=supervisor.app_sock_path)

        await supervisor.start()
        try:
            record = await call("add", {
                "kind": "integration", "slug": "mcp", "label": "Mixed schemas", "user_suffix": "schemas",
                "operation_grants": ["mcp.read_value", "mcp.write_value"],
                "auth_blob": auth, "discovered_operations": await discovered(state),
            })
            connection_id = record["id"]
            state["schemas"]["write_value"] = {"type": "object", "properties": {"value": {"type": "integerish"}}}
            raw_catalog = await discovered(state)
            await call("reconnect", {"id": connection_id, "auth_blob": auth, "discovered_operations": raw_catalog})
            for restart in (False, True):
                if restart:
                    await supervisor.stop()
                    await supervisor.start()
                record = (await call("list", {}))["connections"][0]
                assert record["state"] == "running"
                assert record["operation_grants"] == ["mcp.read_value", "mcp.write_value"]
                assert record["available_operation_ids"] == ["mcp.read_value"]
                assert record["operations"][1]["unavailable_reason"]
                assert [operation["input_schema"] for operation in record["operations"]] == [
                    operation["input_schema"] for operation in raw_catalog
                ]
                connection = IntegrationConnection(
                    connection_id, "mcp", operation_grants=frozenset(record["operation_grants"]),
                    discovered_operations=parse_discovered_operations(json.dumps(record["operations"])),
                )
                assert len(connection_tools(connection, invoke=IntegrationService(supervisor.app_sock_path).invoke)) == 1
                rejected = await rpc(record["socket"], "mcp.write_value")
                assert rejected["error"]["code"] == "NOT_FOUND"
                accepted = await rpc(record["socket"], "mcp.read_value")
                assert "error" not in accepted, accepted
            assert [call["name"] for call in state["calls"]] == ["read_value", "read_value"]
            await call("update", {"id": connection_id, "operation_grants": ["mcp.read_value", "mcp.write_value"]})
            record = (await call("list", {}))["connections"][0]
            assert record["operation_grants"] == ["mcp.read_value"]
        finally:
            await supervisor.stop()
