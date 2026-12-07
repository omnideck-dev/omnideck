"""Supervisor side of the private control channel over a broker's inherited pipes.

Stdin belongs to the spawning supervisor; stdout carries READY followed by
framed acknowledgements.
"""

from __future__ import annotations

import asyncio
from typing import Any

from broker_protocol import encode_frame, read_frame
from broker_runtime import CredentialRejected

GRANT_UPDATE_TIMEOUT = 5.0
CREDENTIAL_UPDATE_TIMEOUT = 30.0


async def credential_command(
    proc: asyncio.subprocess.Process,
    command: str,
    update_id: str,
    credentials: dict[str, str] | None = None,
) -> None:
    """Send one serialized control command; never echo secrets in replies/errors.

    Only a well-formed prepare rejection guarantees no change. Other failures
    are ambiguous and require stopping the child before recovery from disk.
    """
    if proc.stdin is None or proc.stdout is None or proc.returncode is not None:
        raise ConnectionError("broker credential control unavailable")
    request: dict[str, Any] = {"command": command, "id": update_id}
    if credentials is not None:
        request["credentials"] = credentials
    async with asyncio.timeout(CREDENTIAL_UPDATE_TIMEOUT):
        proc.stdin.write(encode_frame(request))
        await proc.stdin.drain()
        response = await read_frame(proc.stdout)
        expected = {"command": command, "id": update_id, "status": "ok"}
        if response == expected:
            return
        if command == "prepare_credentials":
            for code in ("AUTH", "BAD_REQUEST", "UPSTREAM"):
                if response == {**expected, "status": "rejected", "code": code}:
                    raise CredentialRejected(code)
        raise ConnectionError("invalid broker credential acknowledgement")


async def update_broker_grants(proc: asyncio.subprocess.Process, grants: frozenset[str]) -> None:
    """Wait for the running child to install exactly these grants.

    The manager serializes connection mutations. A timeout or invalid reply is
    ambiguous: the caller must stop this child, not retry on the same stream.
    """
    if proc.stdin is None or proc.stdout is None or proc.returncode is not None:
        raise ConnectionError("broker grant control unavailable")
    expected = sorted(grants)
    async with asyncio.timeout(GRANT_UPDATE_TIMEOUT):
        proc.stdin.write(encode_frame({"grants": expected}))
        await proc.stdin.drain()
        response = await read_frame(proc.stdout)
        if response != {"grants": expected}:
            raise ConnectionError("invalid broker grant acknowledgement")
