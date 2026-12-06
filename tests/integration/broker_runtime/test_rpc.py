"""Length-prefixed JSON framing on a real broker process's socket."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from tests.integration.broker_runtime.broker_process import BrokerProcess, encode, read, rpc, running_broker

MAX_FRAME_BYTES = 64 * 1024 * 1024
FIELDS = {"TEST_TOKEN": "token", "TEST_EXPECTED_TOKEN": "token", "TEST_INITIAL_VALUE": "initial"}


@asynccontextmanager
async def granted_broker(tmp_path: Path) -> AsyncIterator[BrokerProcess]:
    async with running_broker(
        "brokers._test_broker", tmp_path, grants=["test.value.get", "test.value.set"], env=FIELDS,
    ) as broker:
        yield broker


@asynccontextmanager
async def connection(broker: BrokerProcess) -> AsyncIterator[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
    reader, writer = await asyncio.open_unix_connection(str(broker.socket))
    try:
        yield reader, writer
    finally:
        writer.close()
        await writer.wait_closed()


async def test_result_and_error_frames_keep_the_request_id(tmp_path: Path) -> None:
    async with granted_broker(tmp_path) as broker, connection(broker) as (reader, writer):
        writer.write(encode({"id": 7, "verb": "test.value.get", "args": {}}))
        assert await read(reader) == {"id": 7, "result": {"value": "initial"}}
        writer.write(encode({"id": 8, "verb": "test.value.set", "args": {"value": ""}}))
        assert await read(reader) == {
            "id": 8, "error": {"code": "BAD_REQUEST", "message": "'value' required (non-empty string)"},
        }


async def test_one_connection_serves_many_requests(tmp_path: Path) -> None:
    async with granted_broker(tmp_path) as broker, connection(broker) as (reader, writer):
        for index in range(1, 4):
            writer.write(encode({"id": index, "verb": "test.value.set", "args": {"value": f"v{index}"}}))
            assert await read(reader) == {"id": index, "result": {"value": f"v{index}"}}


@pytest.mark.parametrize("frame", [
    {"id": 1, "verb": 123, "args": {}},
    {"id": 1, "verb": "test.value.get", "args": []},
])
async def test_malformed_verb_or_args_are_rejected_and_the_connection_stays_open(tmp_path: Path, frame) -> None:
    async with granted_broker(tmp_path) as broker, connection(broker) as (reader, writer):
        writer.write(encode(frame))
        assert await read(reader) == {
            "id": 1, "error": {"code": "BAD_REQUEST", "message": "missing or malformed verb/args"},
        }
        writer.write(encode({"id": 2, "verb": "test.value.get", "args": {}}))
        assert await read(reader) == {"id": 2, "result": {"value": "initial"}}


@pytest.mark.parametrize("raw,message", [
    ((0).to_bytes(4, "big"), "invalid frame length: 0"),
    ((MAX_FRAME_BYTES + 1).to_bytes(4, "big"), f"invalid frame length: {MAX_FRAME_BYTES + 1}"),
    (len(b"not json").to_bytes(4, "big") + b"not json", "malformed JSON: Expecting value: line 1 column 1 (char 0)"),
])
async def test_undecodable_frames_get_an_unkeyed_error_then_close(tmp_path: Path, raw, message) -> None:
    async with granted_broker(tmp_path) as broker, connection(broker) as (reader, writer):
        writer.write(raw)
        await writer.drain()
        assert await read(reader) == {"error": {"code": "BAD_REQUEST", "message": message}}
        with pytest.raises(asyncio.IncompleteReadError):
            await reader.readexactly(1)


async def test_stale_socket_file_is_replaced_and_mode_allows_the_group(tmp_path: Path) -> None:
    stale = tmp_path / "stale"
    stale.write_text("stale")
    async with running_broker(
        "brokers._test_broker", tmp_path, grants=["test.value.get"],
        env={**FIELDS, "BROKER_SOCKET": str(stale)},
    ):
        assert stale.is_socket()
        assert stale.stat().st_mode & 0o777 == 0o660
        assert await rpc(stale, "test.value.get") == {"id": 1, "result": {"value": "initial"}}
