"""Minimal wire-format servers that stand in for a supervisor or a broker."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from tests.integration.broker_runtime.broker_process import encode, read

Reply = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


def error(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def result(value: Any) -> dict[str, Any]:
    return {"result": value}


@asynccontextmanager
async def fake_socket(path: Path, reply: Reply) -> AsyncIterator[None]:
    """Answer each request frame with ``reply(verb, args)`` merged with the request id."""

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                try:
                    frame = await read(reader)
                except asyncio.IncompleteReadError:
                    return
                writer.write(encode({"id": frame["id"], **await reply(frame["verb"], frame["args"])}))
                await writer.drain()
        finally:
            writer.close()

    server = await asyncio.start_unix_server(serve, path=str(path))
    async with server:
        yield
