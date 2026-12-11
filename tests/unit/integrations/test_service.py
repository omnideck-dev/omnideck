from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from integrations import IntegrationAuthFailed, IntegrationError, IntegrationNotConnected, IntegrationPermissionDenied
from integrations import IntegrationService
from tests.unit.integrations.fake_sockets import fake_integration_sockets, fake_socket, socket_dir

SOCKET = Path("/run/test/app.sock")


@pytest.fixture(params=["list_connections", "invoke"])
def service_call(request):
    """Exercise the same failure contract at both transport boundaries."""
    method = request.param

    async def run(error):
        service = IntegrationService(SOCKET)
        with patch("asyncio.open_unix_connection", side_effect=error):
            if method == "list_connections":
                return await service.list_connections()
            return await service.invoke("gmail_work", "email.messages.search", {})

    return run


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", [
    FileNotFoundError, ConnectionRefusedError, ConnectionResetError, BrokenPipeError, TimeoutError, OSError,
])
async def test_service_wraps_transport_errors_with_original_cause(service_call, error_type) -> None:
    error = error_type("transport failed")
    with pytest.raises(IntegrationError, match="transport failed") as caught:
        await service_call(error)
    assert caught.value.__cause__ is error


@pytest.mark.asyncio
async def test_service_preserves_cancellation(service_call) -> None:
    error = asyncio.CancelledError("unchanged")
    with pytest.raises(asyncio.CancelledError) as caught:
        await service_call(error)
    assert caught.value is error


@pytest.mark.asyncio
@pytest.mark.parametrize("code,error_type", [
    ("AUTH", IntegrationAuthFailed),
    ("PERMISSION_DENIED", IntegrationPermissionDenied),
])
async def test_invoke_preserves_broker_domain_errors(code, error_type) -> None:
    async def broker(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"error": {"code": code, "message": "unchanged"}}

    with socket_dir() as folder:
        async with fake_integration_sockets(folder, broker) as app_sock:
            with pytest.raises(error_type, match="unchanged"):
                await IntegrationService(app_sock).invoke("gmail_work", "email.messages.search", {})


@pytest.mark.asyncio
async def test_invoke_preserves_not_connected() -> None:
    async def supervisor(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"error": {"code": "NOT_FOUND", "message": "unchanged"}}

    with socket_dir() as folder:
        async with fake_socket(folder / "app.sock", supervisor):
            with pytest.raises(IntegrationNotConnected, match="unchanged"):
                await IntegrationService(folder / "app.sock").invoke("gmail_work", "email.messages.search", {})


@pytest.mark.asyncio
@pytest.mark.parametrize("operation_id", ["email.messages.search", "mcp.read"])
async def test_invoke_passes_canonical_operation_to_broker_unchanged(operation_id) -> None:
    captured = []

    async def broker(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        captured.append((verb, args))
        return {"result": {"headers": []}}

    with socket_dir() as folder:
        async with fake_integration_sockets(folder, broker) as app_sock:
            result = await IntegrationService(app_sock).invoke(
                "gmail_work",
                operation_id,
                {"folder": "INBOX", "query": "invoice"},
            )
    assert result == {"headers": []}
    assert captured == [(operation_id, {"folder": "INBOX", "query": "invoice"})]


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [["a"], "text", None])
async def test_invoke_rejects_a_broker_result_that_is_not_an_object(result) -> None:
    async def broker(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"result": result}

    with socket_dir() as folder:
        async with fake_integration_sockets(folder, broker) as app_sock:
            with pytest.raises(IntegrationError, match="broker result must be an object"):
                await IntegrationService(app_sock).invoke("gmail_work", "email.messages.search", {})


@pytest.mark.asyncio
@pytest.mark.parametrize("operation_id", ["email.future", "search_messages", "mcp.invalid/name"])
async def test_unknown_operation_is_rejected_before_transport(operation_id) -> None:
    with patch("asyncio.open_unix_connection") as connect:
        with pytest.raises(IntegrationError, match="unknown integration operation"):
            await IntegrationService(SOCKET).invoke(
                "gmail_work",
                operation_id,
                {},
            )
    connect.assert_not_called()


async def _list_connections(response: dict[str, Any]) -> list[dict[str, Any]]:
    async def supervisor(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        return response

    with socket_dir() as folder:
        async with fake_socket(folder / "app.sock", supervisor):
            return await IntegrationService(folder / "app.sock").list_connections()


@pytest.mark.asyncio
async def test_list_connections_requests_only_integrations() -> None:
    connection = {
        "id": "gmail_work",
        "kind": "integration",
        "state": "auth_failed",
        "operation_grants": ["email.messages.search"],
        "available_operation_ids": ["email.messages.search", "email.messages.send"],
        "operations": [
            {"id": "email.messages.search", "title": "Search email"},
            {"id": "email.messages.send", "title": "Send email"},
        ],
    }
    requests = []

    async def supervisor(verb: str, args: dict[str, Any]) -> dict[str, Any]:
        requests.append((verb, args))
        return {"result": {"connections": [connection]}}

    with socket_dir() as folder:
        async with fake_socket(folder / "app.sock", supervisor):
            assert await IntegrationService(folder / "app.sock").list_connections() == [connection]
    assert requests == [("list", {"kind": "integration"})]


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    None, [], {}, {"integrations": []}, {"connections": None},
    {"connections": {}}, {"connections": "bad"}, {"connections": [None]},
])
async def test_list_connections_rejects_malformed_supervisor_data(response) -> None:
    with pytest.raises(IntegrationError, match="integration list response"):
        await _list_connections({"result": response})


@pytest.mark.asyncio
async def test_empty_connections_do_not_fall_back_to_legacy_data() -> None:
    assert await _list_connections({"result": {"connections": [], "integrations": [{"id": "stale"}]}}) == []
