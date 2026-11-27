"""The MCP broker process enforces grants in front of a real SDK server."""

from mcp.server import MCPServer

from tests.integration.brokering.mcp.fixtures import mcp_broker
from tests.integration.brokering.mcp.test_sdk_transport import serve_sdk


async def test_discovery_grants_revocation_and_error_results(tmp_path):
    server = MCPServer("grant fixture")
    calls = []

    @server.tool()
    def set_value(value: str) -> str:
        """Set the fixture value."""
        calls.append(value)
        return value

    async with serve_sdk(server) as endpoint, mcp_broker(tmp_path, endpoint) as broker:
        denied = await broker.call("mcp.set_value", {"value": "denied"})
        assert denied["error"]["code"] == "PERMISSION_DENIED"
        assert "not enabled" in denied["error"]["message"]
        assert calls == []
        assert await broker.control({"grants": ["mcp.set_value"]}) == {"grants": ["mcp.set_value"]}
        result = await broker.call("mcp.set_value", {"value": "selected"})
        assert result["result"]["content"][0]["text"] == "selected"
        assert calls == ["selected"]
        await broker.control({"grants": []})
        revoked = await broker.call("mcp.set_value", {"value": "revoked"})
        assert revoked["error"]["code"] == "PERMISSION_DENIED"
        assert calls == ["selected"]


async def test_empty_catalog_connects_without_tools(tmp_path):
    async with serve_sdk(MCPServer("empty")) as endpoint, mcp_broker(tmp_path, endpoint, grants=["mcp.missing"]) as broker:
        missing = await broker.call("mcp.missing")
        assert missing["error"]["code"] == "NOT_FOUND"
