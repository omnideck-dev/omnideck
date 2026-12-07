"""A real loopback listener that plays the browser's return leg of an OAuth sign-in."""

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

from aiohttp import web
from mcp.client.auth import AuthorizationCodeResult

CALLBACK_PATH = "/api/integrations/mcp/oauth/callback"


class LoopbackCallback:
    """Accepts one callback whose state matches the authorize URL it was armed with."""

    def __init__(self, redirect_uri: str) -> None:
        self.redirect_uri = redirect_uri
        self._state: str | None = None
        self._result: asyncio.Future[AuthorizationCodeResult] = asyncio.get_running_loop().create_future()

    def arm(self, authorization_url: str) -> None:
        self._state = parse_qs(urlsplit(authorization_url).query)["state"][0]

    async def wait_for_result(self) -> AuthorizationCodeResult:
        return await self._result

    def receive(self, query: dict[str, str]) -> web.Response:
        if self._state is None or query.get("state") != self._state or self._result.done():
            return web.Response(status=410, text="This sign-in attempt is no longer waiting.")
        self._result.set_result(AuthorizationCodeResult(
            code=query.get("code", ""), state=query["state"], iss=query.get("iss"),
        ))
        return web.Response(text="Sign-in response received.")

    def cancel(self) -> None:
        if not self._result.done():
            self._result.cancel()


@asynccontextmanager
async def listen_for_oauth() -> AsyncIterator[LoopbackCallback]:
    """Bind a loopback listener on an ephemeral port for one sign-in."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.setblocking(False)
        callback = LoopbackCallback(f"http://localhost:{sock.getsockname()[1]}{CALLBACK_PATH}")
        app = web.Application(client_max_size=1024)

        async def handle(request: web.Request) -> web.Response:
            return callback.receive(dict(request.query))

        app.router.add_get(CALLBACK_PATH, handle, allow_head=False)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        try:
            await runner.setup()
            await web.SockSite(runner, sock).start()
            yield callback
        finally:
            callback.cancel()
            await runner.cleanup()
