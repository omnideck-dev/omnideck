from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from brokering import IntegrationAuthFailed, IntegrationError, IntegrationNotConnected, IntegrationPermissionDenied
from integrations import IntegrationService

SOCKET = Path("/run/test/app.sock")


@pytest.fixture(params=["list_connections", "invoke"])
def service_call(request):
    """Exercise the same failure contract at both transport boundaries."""
    method = request.param

    async def run(error):
        async def fail(*_args, **_kwargs):
            raise error

        service = IntegrationService(SOCKET, call_broker=fail, call_supervisor=fail)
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
@pytest.mark.parametrize("error_type", [
    asyncio.CancelledError,
    IntegrationNotConnected,
    IntegrationAuthFailed,
    IntegrationPermissionDenied,
])
async def test_service_preserves_cancellation_and_domain_errors(service_call, error_type) -> None:
    error = error_type("unchanged")
    with pytest.raises(error_type) as caught:
        await service_call(error)
    assert caught.value is error


@pytest.mark.asyncio
@pytest.mark.parametrize("operation_id", ["email.messages.search", "mcp.read"])
async def test_invoke_passes_canonical_operation_to_broker_unchanged(operation_id) -> None:
    captured = {}

    async def _call(connection_id, verb, arguments, *, app_sock_path):
        captured.update(
            {
                "connection_id": connection_id,
                "verb": verb,
                "arguments": arguments,
                "app_sock_path": app_sock_path,
            }
        )
        return {"headers": []}

    result = await IntegrationService(SOCKET, call_broker=_call).invoke(
        "gmail_work",
        operation_id,
        {"folder": "INBOX", "query": "invoice"},
    )
    assert result == {"headers": []}
    assert captured["verb"] == operation_id
    assert captured["connection_id"] == "gmail_work"
    assert captured["app_sock_path"] == SOCKET


@pytest.mark.asyncio
@pytest.mark.parametrize("operation_id", ["email.future", "search_messages", "mcp.invalid/name"])
async def test_unknown_operation_is_rejected_before_transport(operation_id) -> None:
    called = False

    async def _call(*args, **kwargs):
        nonlocal called
        called = True

    with pytest.raises(IntegrationError, match="unknown integration operation"):
        await IntegrationService(SOCKET, call_broker=_call).invoke(
            "gmail_work",
            operation_id,
            {},
        )
    assert called is False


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

    async def _call(verb, args, *, app_sock_path):
        assert app_sock_path == SOCKET
        assert verb == "list"
        assert args == {"kind": "integration"}
        return {"connections": [connection]}

    assert await IntegrationService(SOCKET, call_supervisor=_call).list_connections() == [connection]


@pytest.mark.asyncio
async def test_list_connections_returns_a_snapshot() -> None:
    connections = [{"id": "gmail_work", "kind": "integration"}]

    async def _call(*_args, **_kwargs):
        return {"connections": connections}

    result = await IntegrationService(SOCKET, call_supervisor=_call).list_connections()
    assert result == connections
    assert result is not connections


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    None, [], {}, {"integrations": []}, {"connections": None},
    {"connections": {}}, {"connections": "bad"}, {"connections": [None]},
])
async def test_list_connections_rejects_malformed_supervisor_data(response) -> None:
    async def _call(*_args, **_kwargs):
        return response

    with pytest.raises(IntegrationError, match="integration list response"):
        await IntegrationService(SOCKET, call_supervisor=_call).list_connections()


@pytest.mark.asyncio
async def test_empty_connections_do_not_fall_back_to_legacy_data() -> None:
    async def _call(*_args, **_kwargs):
        return {"connections": [], "integrations": [{"id": "stale"}]}

    assert await IntegrationService(SOCKET, call_supervisor=_call).list_connections() == []
