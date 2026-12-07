"""Wire-format servers that stand in for the supervisor and a broker."""

from __future__ import annotations

import asyncio
import json
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

Reply = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@contextmanager
def socket_dir() -> Iterator[Path]:
    """Yield a folder with a path short enough for Unix sockets."""
    with tempfile.TemporaryDirectory(prefix="od-") as folder:
        yield Path(folder)


def _frame(payload: dict[str, Any]) -> bytes:
    body = json.dumps(payload).encode()
    return len(body).to_bytes(4, "big") + body


@asynccontextmanager
async def fake_socket(path: Path, reply: Reply) -> AsyncIterator[None]:
    """Answer each request frame with ``reply(verb, args)`` merged with the request id."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                try:
                    length = int.from_bytes(await reader.readexactly(4), "big")
                except asyncio.IncompleteReadError:
                    return
                request = json.loads(await reader.readexactly(length))
                writer.write(_frame({"id": request["id"], **await reply(request["verb"], request["args"])}))
                await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_unix_server(serve, path=str(path))
    async with server:
        yield


@asynccontextmanager
async def fake_integration_sockets(folder: Path, broker: Reply) -> AsyncIterator[Path]:
    """Serve a supervisor that resolves every connection to one broker; yield its socket."""
    app_sock = folder / "app.sock"
    broker_sock = folder / "broker.sock"

    async def supervisor(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"result": {"socket": str(broker_sock)}}

    async with fake_socket(broker_sock, broker), fake_socket(app_sock, supervisor):
        yield app_sock
