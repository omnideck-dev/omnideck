"""Supported application API for discovering and invoking integrations."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from integration_catalog import is_native_operation
from integrations._broker_client import call_broker
from integrations._errors import IntegrationError
from integrations._supervisor_client import call_supervisor
from integrations._supervisor_errors import SupervisorError
from mcp_protocol import is_operation_id

InvokeOperation = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]


class IntegrationService:
    """Structured discovery and invocation with broker-enforced connection grants."""

    def __init__(self, app_sock_path: Path) -> None:
        self._app_sock_path = app_sock_path

    async def list_connections(self) -> list[dict[str, Any]]:
        """List non-secret connections, including available operations and grants."""
        try:
            result = await call_supervisor(
                "list",
                {"kind": "integration"},
                app_sock_path=self._app_sock_path,
            )
        except SupervisorError as exc:
            raise IntegrationError(f"could not list integrations: {exc.message}") from exc
        except (OSError, asyncio.IncompleteReadError) as exc:
            raise IntegrationError(f"could not list integrations: {exc}") from exc
        # Keep wire-format validation here; consumers receive connections, not
        # supervisor envelopes. Do not coerce malformed containers with list().
        if not isinstance(result, dict):
            raise IntegrationError("integration list response must be an object")
        connections = result.get("connections")
        if not isinstance(connections, list) or any(not isinstance(item, dict) for item in connections):
            raise IntegrationError("integration list response must contain an array of objects")
        return list(connections)

    async def invoke(
        self,
        connection_id: str,
        operation_id: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Invoke one canonical operation and return its structured result."""
        if not is_native_operation(operation_id) and not is_operation_id(operation_id):
            raise IntegrationError(f"unknown integration operation: {operation_id}")
        if not isinstance(arguments, dict):
            raise IntegrationError("integration operation arguments must be an object")
        try:
            return await call_broker(
                connection_id,
                operation_id,
                arguments,
                app_sock_path=self._app_sock_path,
            )
        except OSError as exc:
            # The client maps broker errors, but socket I/O can still fail
            # after connecting. Keep transport failures behind this boundary.
            raise IntegrationError(f"could not invoke {operation_id!r} on {connection_id!r}: {exc}") from exc


__all__ = [
    "IntegrationService",
    "InvokeOperation",
]
