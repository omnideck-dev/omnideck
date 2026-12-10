"""Private supervisor-to-child control over inherited process pipes.

This protocol is deliberately absent from the public broker RPC socket. Stdin
belongs to the spawning supervisor; stdout carries READY followed by framed
acknowledgements. Broker logs must stay on stderr.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from broker_protocol import encode_frame, read_frame
from broker_runtime._ready import print_ready


@dataclass
class PreparedBrokerSession:
    """Lifecycle callbacks for a prepared provider-specific broker session.

    The control protocol needs no knowledge of the session's contents. Its
    pending-update ID ensures exactly one activate/discard decision; startup
    callers invoke activate directly. This object does not enforce single use.
    """

    activate: Callable[[], Awaitable[None]]
    discard: Callable[[], Awaitable[None]]


class CredentialRejected(Exception):
    """Definite preparation rejection; the active broker session is unchanged."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _BrokerControl:
    """One pending session replacement per child, on its private pipes only.

    Credential commands prepare/activate/discard a session via callbacks. The
    broker supplies those callbacks; this layer does not authenticate providers
    or persist credentials. Wire command names still describe credential edits.
    """

    def __init__(
        self,
        replace_grants: Callable[[frozenset[str]], None] | None,
        prepare_session: Callable[[dict[str, str]], Awaitable[PreparedBrokerSession]],
    ) -> None:
        self._replace_grants = replace_grants
        self._prepare_session = prepare_session
        self._pending: tuple[str, PreparedBrokerSession] | None = None

    async def handle(self, frame: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(frame, dict):
            raise ValueError("control message must be an object")
        if set(frame) == {"grants"}:
            grants = frame["grants"]
            if self._pending is not None or self._replace_grants is None:
                raise ValueError("grant update unavailable")
            if not isinstance(grants, list) or any(not isinstance(item, str) for item in grants):
                raise ValueError("grant control requires operation IDs")
            snapshot = frozenset(grants)
            self._replace_grants(snapshot)
            return {"grants": sorted(snapshot)}
        command, update_id = frame.get("command"), frame.get("id")
        if not isinstance(update_id, str) or not update_id:
            raise ValueError("credential control requires an update ID")
        reply = {"command": command, "id": update_id, "status": "ok"}
        if command == "prepare_credentials":
            if self._pending is not None:
                raise ValueError("credential update already pending")
            connection_fields = frame.get("credentials")
            if not isinstance(connection_fields, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in connection_fields.items()
            ):
                raise ValueError("credentials must be string fields")
            try:
                candidate = await self._prepare_session(connection_fields)
            except CredentialRejected as exc:
                return {**reply, "status": "rejected", "code": exc.code}
            except (KeyError, ValueError):
                return {**reply, "status": "rejected", "code": "BAD_REQUEST"}
            except Exception:  # noqa: BLE001
                # Upstream errors can contain credentials. Never relay their text.
                return {**reply, "status": "rejected", "code": "UPSTREAM"}
            self._pending = (update_id, candidate)
        elif command in {"activate_credentials", "discard_credentials"}:
            if self._pending is None or self._pending[0] != update_id:
                raise ValueError("no matching prepared credentials")
            _, candidate = self._pending
            self._pending = None
            if command == "activate_credentials":
                await candidate.activate()
            else:
                await candidate.discard()
        else:
            raise ValueError("unknown control command")
        return reply

    async def close(self) -> None:
        if self._replace_grants is not None:
            self._replace_grants(frozenset())
        if self._pending is not None:
            _, candidate = self._pending
            self._pending = None
            await candidate.discard()

    async def receive(self, reader: asyncio.StreamReader) -> None:
        while True:
            reply = await self.handle(await read_frame(reader))
            sys.stdout.buffer.write(encode_frame(reply))
            sys.stdout.buffer.flush()


async def run_with_control(
    serve: Awaitable[None],
    *,
    replace_grants: Callable[[frozenset[str]], None] | None,
    prepare_session: Callable[[dict[str, str]], Awaitable[PreparedBrokerSession]],
) -> None:
    """Serve operations and private control; loss of the parent fails closed."""
    control = _BrokerControl(replace_grants, prepare_session)
    reader = asyncio.StreamReader()
    transport, _ = await asyncio.get_running_loop().connect_read_pipe(
        lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer,
    )
    tasks = []
    try:
        tasks = [asyncio.ensure_future(serve), asyncio.create_task(control.receive(reader))]
        print_ready()
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            await task
    finally:
        transport.close()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await control.close()
