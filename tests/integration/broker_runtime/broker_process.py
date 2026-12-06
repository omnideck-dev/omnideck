"""Run a real broker process and talk to it over its socket and control pipes."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
READY_TIMEOUT = 20.0


def encode(frame: dict[str, Any]) -> bytes:
    body = json.dumps(frame).encode()
    return len(body).to_bytes(4, "big") + body


async def read(reader: asyncio.StreamReader) -> dict[str, Any]:
    length = int.from_bytes(await reader.readexactly(4), "big")
    return json.loads(await reader.readexactly(length))


async def rpc(socket_path: Path | str, verb: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Send one request frame on a fresh connection and return the raw response frame."""
    reader, writer = await asyncio.open_unix_connection(str(socket_path))
    try:
        writer.write(encode({"id": 1, "verb": verb, "args": args or {}}))
        await writer.drain()
        return await read(reader)
    finally:
        writer.close()
        await writer.wait_closed()


@dataclass
class BrokerProcess:
    proc: asyncio.subprocess.Process
    socket: Path

    async def call(self, verb: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        return await rpc(self.socket, verb, args)

    async def control(self, frame: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
        """Write one private control frame to stdin and read its acknowledgement."""
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(encode(frame))
        await self.proc.stdin.drain()
        return await asyncio.wait_for(read(self.proc.stdout), timeout)

    async def wait(self, timeout: float = 10.0) -> int:
        return await asyncio.wait_for(self.proc.wait(), timeout)


async def start_broker(
    module: str,
    tmp_path: Path,
    *,
    grants: Iterable[str] = (),
    env: dict[str, str] | None = None,
) -> BrokerProcess:
    """Spawn ``python -m <module>`` and wait for READY.

    Raises ``RuntimeError`` with the exit code when the broker exits before READY.
    """
    socket = tmp_path / f"broker-{os.getpid()}-{id(env)}.sock"
    child_env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONPATH": str(REPO_ROOT),
        "BROKER_SOCKET": str(socket),
        "OPERATION_GRANTS": json.dumps(sorted(grants)),
        "INTEGRATION_ID": "test",
        **(env or {}),
    }
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-m", module,
        cwd=REPO_ROOT, env=child_env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    assert proc.stdout is not None
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), READY_TIMEOUT)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    if line != b"READY\n":
        code = await asyncio.wait_for(proc.wait(), READY_TIMEOUT)
        raise RuntimeError(f"broker exited before READY with code {code}")
    return BrokerProcess(proc, socket)


async def stop_broker(broker: BrokerProcess) -> None:
    if broker.proc.returncode is None:
        broker.proc.terminate()
        try:
            await asyncio.wait_for(broker.proc.wait(), 5)
        except TimeoutError:
            broker.proc.kill()
            await broker.proc.wait()


@asynccontextmanager
async def running_broker(
    module: str,
    tmp_path: Path,
    *,
    grants: Iterable[str] = (),
    env: dict[str, str] | None = None,
) -> AsyncIterator[BrokerProcess]:
    broker = await start_broker(module, tmp_path, grants=grants, env=env)
    try:
        yield broker
    finally:
        await stop_broker(broker)
