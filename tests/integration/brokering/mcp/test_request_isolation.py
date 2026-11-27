"""One failed MCP request fails only its own tool call, not the broker's session."""

import asyncio
from contextlib import asynccontextmanager

from aiohttp import web
from aiohttp.test_utils import TestServer

from tests.integration.brokering.mcp.fixtures import mcp_broker

GRANTS = ["mcp.drop", "mcp.hold", "mcp.quick"]


@asynccontextmanager
async def wire_server(tmp_path):
    state = {"handshakes": 0, "calls": [], "hold": asyncio.Event(), "release": asyncio.Event()}

    async def handle(request):
        if request.method != "POST":
            return web.Response(status=405)
        packet = await request.json()
        if "id" not in packet:
            return web.Response(status=202)
        response = {"jsonrpc": "2.0", "id": packet["id"]}
        method = packet["method"]
        if method == "server/discover":
            response["error"] = {"code": -32601, "message": "Unknown method"}
        elif method == "initialize":
            state["handshakes"] += 1
            response["result"] = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "isolation fixture", "version": "1"}}
        elif method == "tools/list":
            response["result"] = {"tools": [{"name": name[4:], "inputSchema": {"type": "object"}} for name in GRANTS]}
        else:
            name = packet["params"]["name"]
            state["calls"].append(name)
            if name == "drop":
                request.transport.abort()
                return web.Response(status=500)
            if name == "hold":
                state["hold"].set()
                await state["release"].wait()
            response["result"] = {"content": [{"type": "text", "text": name}]}
        return web.json_response(response)

    app = web.Application()
    app.router.add_route("*", "/mcp", handle)
    async with TestServer(app) as server:
        async with mcp_broker(tmp_path, str(server.make_url("/mcp")), grants=GRANTS) as broker, asyncio.timeout(20):
            yield broker, state


async def test_dropped_request_leaves_other_calls_and_the_session_working(tmp_path):
    async with wire_server(tmp_path) as (broker, state):
        pending = asyncio.create_task(broker.call("mcp.hold"))
        await state["hold"].wait()
        dropped = await broker.call("mcp.drop")
        assert dropped["error"]["code"] == "MCP_NETWORK_ERROR"
        assert "may have completed" in dropped["error"]["message"]
        assert (await broker.call("mcp.quick"))["result"]["content"][0]["text"] == "quick"
        state["release"].set()
        assert (await pending)["result"]["content"][0]["text"] == "hold"
    assert state["handshakes"] == 1
    assert state["calls"] == ["hold", "drop", "quick"]
