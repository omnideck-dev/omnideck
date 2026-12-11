"""Length-prefixed JSON framing shared by the app, the supervisor and the brokers.

Wire format::

    request : <4-byte BE length><JSON: {"id": n, "verb": "...", "args": {...}}>
    success : <4-byte BE length><JSON: {"id": n, "result": ...}>
    error   : <4-byte BE length><JSON: {"id": n, "error": {"code": "...", "message": "..."}}>
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

# Every frame starts with a 4-byte big-endian length header so the receiver can
# read exactly the right number of body bytes without hunting for delimiters.
# 4 bytes gives ~4 GiB max; _MAX_FRAME_BYTES below is the real cap.
_LEN_PREFIX_BYTES = 4

# A guardrail against a runaway handler or a malicious peer demanding gigabytes.
# Real payloads are small (UIDs, headers, event notifications); attachments travel
# out-of-band via a side-channel file path rather than inline in frames. 64 MiB is
# more than enough headroom for legitimate frames.
_MAX_FRAME_BYTES = 64 * 1024 * 1024


class RpcError(Exception):
    """Raised by a verb handler to produce a structured error frame.

    The raised code and message are serialized as ``{"error": {"code", "message"}}``
    on the wire. Any other exception becomes ``{"error": {"code": "INTERNAL", ...}}``.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def encode_frame(obj: dict[str, Any]) -> bytes:
    """Serialize ``obj`` into ``<4-byte BE length><JSON body>``.

    Raises ``RpcError("BAD_REQUEST", ...)`` if the encoded body exceeds the
    frame cap.
    """
    # separators=(",", ":") produces compact JSON (no whitespace between tokens).
    # Nothing reads this by eye; every byte on the wire is worth saving.
    body = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if len(body) > _MAX_FRAME_BYTES:
        msg = "frame exceeds maximum size"
        raise RpcError("BAD_REQUEST", msg)
    # Network byte order (big-endian) is conventional for length-prefixed protocols
    # and matches what non-Python clients would expect if we ever have any.
    return len(body).to_bytes(_LEN_PREFIX_BYTES, "big") + body


async def read_frame(reader: asyncio.StreamReader) -> dict[str, Any]:
    """Read one frame: the length header, then exactly that many body bytes.

    Uses ``readexactly`` so a truncated header or body becomes an
    ``IncompleteReadError`` the caller can handle as a clean peer-close.
    """
    header = await reader.readexactly(_LEN_PREFIX_BYTES)
    length = int.from_bytes(header, "big")
    # Length validation happens before we try to allocate a huge buffer — we refuse
    # to even read a 3 GiB payload rather than OOM ourselves.
    if length <= 0 or length > _MAX_FRAME_BYTES:
        msg = f"invalid frame length: {length}"
        raise RpcError("BAD_REQUEST", msg)
    body = await reader.readexactly(length)
    try:
        frame = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        msg = f"malformed JSON: {exc}"
        raise RpcError("BAD_REQUEST", msg) from exc
    if not isinstance(frame, dict):
        raise RpcError("BAD_REQUEST", "frame must be a JSON object")
    return frame


async def write_frame(writer: asyncio.StreamWriter, obj: dict[str, Any]) -> None:
    """Encode ``obj`` and push it on the writer. Propagates ``RpcError`` on oversize."""
    writer.write(encode_frame(obj))
    # drain() applies backpressure: if the peer is slow to read, wait until the
    # send buffer has room rather than queuing unbounded bytes in memory.
    await writer.drain()
