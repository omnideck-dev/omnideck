"""Local result limits stay actionable through the SDK, HTTP and the broker process."""

import pytest
from mcp.server import MCPServer

from mcp_protocol import MCPRequestError, discover
from tests.integration.mcp_protocol.fixtures import mcp_broker
from tests.integration.mcp_protocol.test_sdk_transport import serve_sdk


@pytest.mark.parametrize("size,code", [
    (1536 * 1024, "MCP_RESULT_SIZE_LIMIT"),
    (4 * 1024 * 1024, "MCP_RESPONSE_SIZE_LIMIT"),
])
async def test_large_tool_results_explain_limit_without_replaying(tmp_path, size, code):
    server = MCPServer("large result fixture")
    calls = []

    @server.tool()
    def large_result() -> str:
        """Return a deliberately oversized result."""
        calls.append(True)
        return "x" * size

    async with serve_sdk(server) as endpoint, mcp_broker(tmp_path, endpoint, grants=["mcp.large_result"]) as broker:
        error = (await broker.call("mcp.large_result"))["error"]
    assert error["code"] == code
    assert "MiB limit" in error["message"]
    assert "may have completed" in error["message"]
    assert "Check the service before retrying" in error["message"]
    assert calls == [True]


class _Tool:
    def __init__(self, description=""):
        self.name, self.title, self.description = "read", None, ""
        self.input_schema = {"type": "object", **({"description": description} if description else {})}


class _Page:
    def __init__(self, tools):
        self.tools, self.next_cursor = tools, None


class _Client:
    def __init__(self, page=None, error=None):
        self._page, self._error = page, error

    async def list_tools(self, cursor=None):
        if self._error:
            raise self._error
        return self._page


@pytest.mark.parametrize("client,code,detail", [
    (_Client(_Page([_Tool()] * 501)), "MCP_TOOL_COUNT_LIMIT", "500 tools"),
    (_Client(_Page([_Tool("x" * (1024 * 1024))])), "MCP_CATALOG_SIZE_LIMIT", "1 MiB limit"),
    (_Client(error=TimeoutError("secret upstream response")), "MCP_DISCOVERY_TIMEOUT", "30-second limit"),
])
async def test_discovery_limits_explain_themselves_without_upstream_detail(client, code, detail):
    with pytest.raises(MCPRequestError) as caught:
        await discover(client)
    assert caught.value.code == code
    assert detail in caught.value.message
    assert "secret" not in caught.value.message
