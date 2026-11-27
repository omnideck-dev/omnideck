"""Integration tools called the way the agent loop calls them."""

from __future__ import annotations

import asyncio
import json
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest

from brokering import parse_discovered_operations
from settings import load_config
from integrations import IntegrationConnection
from tests.unit.agent_core._execution_inputs import call_tool
from tools import connection_tools

Reply = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


def _count_tool(invoke: AsyncMock) -> Any:
    schema = {
        "type": "object",
        "properties": {"count": {"type": "integer"}},
        "required": ["count"],
        "additionalProperties": False,
    }
    operations = parse_discovered_operations(json.dumps([
        {"id": "mcp.record_count", "title": "Record count", "description": "Record an integer.", "input_schema": schema},
    ]))
    connection = IntegrationConnection(
        "fixture", "mcp", label="Fixture", discovered_operations=operations,
        operation_grants=frozenset({"mcp.record_count"}),
    )
    [tool] = connection_tools(connection, invoke=invoke)
    return tool


@pytest.mark.parametrize("arguments", [{}, {"count": "2"}, {"count": True}, {"count": 2, "extra": 1}])
async def test_invalid_agent_arguments_never_reach_a_remote_mcp_tool(arguments):
    invoke = AsyncMock(return_value={"content": [{"type": "text", "text": "recorded"}]})
    tool = _count_tool(invoke)

    _call, result = await call_tool(tool, arguments, name=tool.__name__)

    assert result.startswith("Argument validation failed:"), result
    invoke.assert_not_awaited()


async def test_valid_agent_arguments_reach_the_remote_mcp_tool():
    invoke = AsyncMock(return_value={"content": [{"type": "text", "text": "recorded 2"}]})
    tool = _count_tool(invoke)

    _call, result = await call_tool(tool, {"count": 2}, name=tool.__name__)

    assert "recorded 2" in result
    invoke.assert_awaited_once_with("fixture", "mcp.record_count", {"count": 2})


def _frame(payload: dict[str, Any]) -> bytes:
    body = json.dumps(payload).encode()
    return len(body).to_bytes(4, "big") + body


@asynccontextmanager
async def _socket(path: Path, reply: Reply) -> AsyncIterator[None]:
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


@pytest.mark.parametrize("renewal,notice", [
    ("renewed", "Authorization was renewed."),
    ("newer", "Newer authorization is already available."),
    ("failed", "Authorization could not be renewed."),
])
async def test_send_email_shows_renewal_guidance_after_broker_auth_failure(renewal, notice):
    sent: list[str] = []
    renewals: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="od-") as folder:
        sockets = Path(folder)

        async def broker(verb: str, args: dict[str, Any]) -> dict[str, Any]:
            sent.append(verb)
            return {"error": {"code": "AUTH", "message": "Access token rejected"}}

        async def supervisor(verb: str, args: dict[str, Any]) -> dict[str, Any]:
            if verb == "resolve":
                return {"result": {"socket": str(sockets / "broker.sock"), "authorization_generation": "generation"}}
            renewals.append({"verb": verb, **args})
            if renewal == "failed":
                return {"error": {"code": "AUTH", "message": "private token response"}}
            return {"result": {"renewed": renewal == "renewed"}}

        load_config().integrations.app_sock_path = str(sockets / "app.sock")
        connection = IntegrationConnection(
            "google", "google", label="Work mail", operation_grants=frozenset({"email.messages.send"}),
        )
        [tool] = connection_tools(connection)
        async with _socket(sockets / "broker.sock", broker), _socket(sockets / "app.sock", supervisor):
            _call, result = await call_tool(
                tool, {"to": "a@example.test", "subject": "Hello", "body": "Hi"}, name=tool.__name__,
            )

    assert sent == ["email.messages.send"]
    assert renewals == [{"verb": "renew_authorization", "id": "google", "generation": "generation"}]
    assert notice in result
    assert "The operation was not retried" in result
    assert "Check the service before retrying" in result
    assert "private token response" not in result
