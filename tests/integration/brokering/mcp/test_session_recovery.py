"""Broker reconnects and single-dispatch semantics across MCP transport loss."""

import asyncio

from aiohttp import web
from aiohttp.test_utils import TestServer

from tests.integration.brokering.mcp.fixtures import mcp_broker


def text(frame):
    return frame["result"]["content"][0]["text"]


async def test_unconfirmed_result_reconnects_once_preserving_grants_and_inflight_calls(tmp_path):
    handshakes = []
    calls = []
    hold, release = asyncio.Event(), asyncio.Event()
    rediscover, publish = asyncio.Event(), asyncio.Event()

    async def handle(request):
        assert request.headers["Authorization"] == "Bearer session-test"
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
            handshakes.append(True)
            response["result"] = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "session fixture", "version": "1"}}
        elif method == "tools/list":
            available = ["write", "hold", "read", "revoked", "removed"]
            if len(handshakes) == 2:
                rediscover.set()
                await publish.wait()
                available.remove("removed")
            response["result"] = {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in available]}
        else:
            assert method == "tools/call"
            name = packet["params"]["name"]
            calls.append(name)
            if name == "write":
                return web.Response(status=500)
            if name == "hold":
                hold.set()
                await release.wait()
            response["result"] = {"content": [{"type": "text", "text": name}]}
        return web.json_response(response)

    app = web.Application()
    app.router.add_route("*", "/mcp", handle)
    grants = ["mcp.hold", "mcp.read", "mcp.removed", "mcp.revoked", "mcp.write"]
    async with TestServer(app) as server:
        endpoint = str(server.make_url("/mcp"))
        async with mcp_broker(tmp_path, endpoint, token="session-test", grants=grants) as broker, asyncio.timeout(20):
            pending = asyncio.create_task(broker.call("mcp.hold"))
            try:
                await hold.wait()
                unconfirmed = await broker.call("mcp.write")
                assert "may have completed" in unconfirmed["error"]["message"]
                ungranted = await broker.call("mcp.ungranted")
                assert "not enabled" in ungranted["error"]["message"]
                assert calls == ["hold", "write"] and len(handshakes) == 1
                revoked = asyncio.create_task(broker.call("mcp.revoked"))
                await rediscover.wait()
                reads = asyncio.gather(broker.call("mcp.read"), broker.call("mcp.read"))
                await asyncio.sleep(0.2)
                remaining = [grant for grant in grants if grant != "mcp.revoked"]
                assert await broker.control({"grants": remaining}) == {"grants": remaining}
                publish.set()
                assert "not enabled" in (await revoked)["error"]["message"]
                assert [text(frame) for frame in await reads] == ["read", "read"]
                removed = await broker.call("mcp.removed")
                assert "no longer available" in removed["error"]["message"]
                assert not pending.done()
            finally:
                publish.set()
                release.set()
                assert text(await pending) == "hold"
    assert len(handshakes) == 2 and calls == ["hold", "write", "read", "read"]


async def test_failed_reconnect_sends_no_tool_and_a_later_reconnect_succeeds(tmp_path):
    handshakes, calls = [], []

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
            handshakes.append(True)
            response["result"] = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                  "serverInfo": {"name": "reconnect fixture", "version": "1"}}
        elif method == "tools/list":
            if len(handshakes) == 2:
                return web.Response(status=503)
            response["result"] = {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in ("fail", "status")]}
        else:
            name = packet["params"]["name"]
            calls.append(name)
            if name == "fail":
                return web.Response(status=500)
            response["result"] = {"content": [{"type": "text", "text": "ready"}]}
        return web.json_response(response)

    app = web.Application()
    app.router.add_route("*", "/mcp", handle)
    async with TestServer(app) as server:
        endpoint = str(server.make_url("/mcp"))
        async with mcp_broker(tmp_path, endpoint, grants=["mcp.fail", "mcp.status"]) as broker, asyncio.timeout(20):
            assert "may have completed" in (await broker.call("mcp.fail"))["error"]["message"]
            failed = await broker.call("mcp.status")
            assert "not invoked" in failed["error"]["message"]
            assert calls == ["fail"]
            assert text(await broker.call("mcp.status")) == "ready"
    assert calls == ["fail", "status"] and len(handshakes) == 3
