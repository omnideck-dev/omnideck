"""Test doubles for the services the server reaches outside the process."""

from __future__ import annotations

import asyncio
import json

from pathlib import Path

from brokering import IntegrationNotConnected
from settings import AppConfig, HomeConfig, VirtualComputerConfig

HEADERS = {"X-Requested-With": "XMLHttpRequest"}


def app_config(home: Path, container_home: Path, **sections) -> AppConfig:
    """An application config with its state in ``home`` and the container home at ``container_home``."""
    return AppConfig(
        settings=HomeConfig(home_dir=str(home)),
        virtual_computer=VirtualComputerConfig(home_dir=str(container_home)),
        **sections,
    )


def _not_configured(name: str):
    raise ValueError(f"Provider {name!r} is not configured")


class StubProviders:
    """Answers every provider name through ``provider_for`` and records resets."""

    def __init__(self, provider_for=_not_configured) -> None:
        self._provider_for = provider_for
        self.resets: list[str | None] = []

    def get(self, provider_name: str):
        return self._provider_for(provider_name)

    def reset(self, provider_name: str | None = None) -> None:
        self.resets.append(provider_name)


class FakeIntegrationService:
    """Answers discovery with the connections a test sets. No connection runs operations."""

    def __init__(self, connections: list[dict] | None = None) -> None:
        self.connections = list(connections or [])

    async def list_connections(self) -> list[dict]:
        return list(self.connections)

    async def invoke(self, connection_id: str, operation_id: str, arguments: dict):
        raise IntegrationNotConnected(connection_id)


async def supervisor_not_running(verb: str, args: dict) -> dict:
    raise FileNotFoundError("app.sock")


class FakeSupervisor:
    """Records every request and answers from a per-verb handler."""

    def __init__(self, **handlers) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.handlers = handlers

    async def __call__(self, verb: str, args: dict) -> dict:
        self.calls.append((verb, args))
        handler = self.handlers.get(verb)
        if handler is None:
            raise AssertionError(f"unexpected supervisor call: {verb}")
        if isinstance(handler, BaseException):
            raise handler
        result = handler(args) if callable(handler) else handler
        if hasattr(result, "__await__"):
            result = await result
        return result


class ActivityStream:
    """Reads the app-wide activity stream one message at a time."""

    def __init__(self, response) -> None:
        self.response = response

    @classmethod
    async def open(cls, client) -> "ActivityStream":
        response = await client.get("/api/chat/activity")
        assert response.status == 200
        return cls(response)

    async def next(self, *, skip: tuple[str, ...] = (), timeout: float = 2) -> dict:
        async with asyncio.timeout(timeout):
            while True:
                line = await self.response.content.readline()
                if not line:
                    raise EOFError("activity stream closed")
                if line.startswith(b"data: "):
                    message = json.loads(line[len(b"data: "):])
                    if message["type"] not in skip:
                        return message

    def close(self) -> None:
        self.response.close()
