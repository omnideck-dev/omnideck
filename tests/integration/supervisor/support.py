"""Run an in-process supervisor and observe it only through its sockets and files."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import struct
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

from brokering import CatalogEntry, call_supervisor
from supervisor import HostPath, Supervisor
from brokering import build_integration_catalog
from tests.integration.brokering.broker_process import rpc

GET = "test.value.get"
SET = "test.value.set"
TEST_TOKEN = "omnideck-test-token"
CREDS = {"token": TEST_TOKEN}


def fixture_catalog() -> dict[str, CatalogEntry]:
    return {"test": build_integration_catalog(include_test_integrations=True)["test"]}


def http_catalog() -> dict[str, CatalogEntry]:
    return {"http": build_integration_catalog()["http"]}


def host_paths(tmp_path: Path) -> dict[str, HostPath]:
    return {
        "downloads": HostPath(
            path=tmp_path / "attachments", description="test downloads dir",
            owner="test", group="test", mode=0o3770,
        ),
    }


def make_supervisor(tmp_path: Path, catalog: dict[str, CatalogEntry], **kwargs: Any) -> Supervisor:
    return Supervisor(
        vault_dir=tmp_path / "vault", app_sock_path=tmp_path / "app.sock",
        sockets_dir=tmp_path / "sockets", host_paths=host_paths(tmp_path), catalog=catalog, **kwargs,
    )


@asynccontextmanager
async def running(tmp_path: Path, catalog: dict[str, CatalogEntry], **kwargs: Any) -> AsyncIterator[Supervisor]:
    supervisor = make_supervisor(tmp_path, catalog, **kwargs)
    await supervisor.start()
    try:
        yield supervisor
    finally:
        await supervisor.stop()


async def ask(supervisor: Supervisor, verb: str, **args: Any) -> dict[str, Any]:
    return await call_supervisor(verb, args, app_sock_path=supervisor.app_sock_path)


async def connection(supervisor: Supervisor, connection_id: str) -> dict[str, Any] | None:
    listed = await ask(supervisor, "list")
    return next((item for item in listed["connections"] if item["id"] == connection_id), None)


async def add_test(supervisor: Supervisor, grants: list[str] | None = None, **args: Any) -> dict[str, Any]:
    return await ask(
        supervisor, "add", slug="test", label="test", auth_blob=dict(CREDS),
        operation_grants=[GET, SET] if grants is None else grants, **args,
    )


async def call(socket_path: str | Path, verb: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return await rpc(socket_path, verb, args)


def broker_pid(socket_path: str | Path) -> int:
    """Return the process serving a broker socket, as the kernel reports it."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(str(socket_path))
        credentials = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    pid, _uid, _gid = struct.unpack("3i", credentials)
    return pid


def broker_pids(sockets_dir: Path) -> set[int]:
    """Live processes whose environment points at a socket in ``sockets_dir``."""
    marker = f"BROKER_SOCKET={sockets_dir}".encode()
    found = set()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if marker in (proc / "environ").read_bytes() and " Z " not in (proc / "stat").read_text():
                found.add(int(proc.name))
        except OSError:
            continue
    return found


def vault_snapshot(supervisor: Supervisor) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in supervisor.vault_dir.rglob("*") if path.is_file()}


@contextmanager
def read_only(directory: Path):
    """Make every write into ``directory`` fail until the block exits."""
    mode = directory.stat().st_mode
    directory.chmod(0o500)
    try:
        yield
    finally:
        directory.chmod(mode)


@contextmanager
def paused(pid: int):
    """Stop a process so it cannot answer its control pipe until the block exits."""
    os.kill(pid, signal.SIGSTOP)
    try:
        yield
    finally:
        try:
            os.kill(pid, signal.SIGCONT)
        except ProcessLookupError:
            pass


async def wait_for(predicate: Callable[[], Awaitable[bool]], timeout: float = 15.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if await predicate():
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"condition not met within {timeout}s")


async def state_is(supervisor: Supervisor, connection_id: str, state: str) -> bool:
    record = await connection(supervisor, connection_id)
    return record is not None and record["state"] == state
