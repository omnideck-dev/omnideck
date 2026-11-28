"""Test doubles for the services the server reaches outside the process."""

from __future__ import annotations

import asyncio
import json
from functools import partial
from pathlib import Path

from agent_runtime import AgentFactory, AgentRunner, AgentRuntime
from brokering import IntegrationNotConnected
from browser import BrowserProfileStore, BrowserRuntime
from conversations import ConversationStore, generate_conversation_title
from goals import GoalRunExtension, GoalStore
from integrations import IntegrationConnectionCache
from providers import VisionModel
from scheduling import Scheduler
from settings import AppConfig, HomeConfig, VirtualComputerConfig
from tool_catalog import tool_categories

HEADERS = {"X-Requested-With": "XMLHttpRequest"}


def app_config(home: Path, container_home: Path, **sections) -> AppConfig:
    """An application config with its state in ``home`` and the container home at ``container_home``."""
    return AppConfig(
        settings=HomeConfig(home_dir=str(home)),
        virtual_computer=VirtualComputerConfig(home_dir=str(container_home)),
        **sections,
    )


def fill_services(services: dict) -> dict:
    """Add each service ``create_app`` needs that ``services`` lacks, built from the given stores as the app builds it."""
    config = services["config"]
    settings = services["settings"]
    providers = services["providers"]
    conversation_files = services["conversation_files"]
    integrations = services["integrations"]
    services.setdefault("integration_cache", IntegrationConnectionCache(integrations))
    services.setdefault("goal_store", GoalStore(conversation_files.root))
    services.setdefault(
        "browser_runtime", BrowserRuntime(BrowserProfileStore(Path(config.settings.home_dir) / "browser" / "profiles")),
    )
    vision = VisionModel(settings, providers.get)
    services.setdefault("tool_categories", partial(
        tool_categories, routines=services["routine_store"], profiles=services["profiles"],
        custom_tools_enabled=settings.custom_tools_enabled, vision=vision, invoke=integrations.invoke,
    ))
    services.setdefault(
        "generate_title", partial(generate_conversation_title, settings=settings, provider_for=providers.get),
    )
    services.setdefault("scheduler", Scheduler(
        limits=config.scheduling.max_concurrent, poll_interval=config.scheduling.poll_interval,
        shutdown_timeout=config.scheduling.shutdown_timeout,
    ))
    if "agent_runtime" not in services:
        factory = AgentFactory(
            profiles=services["profiles"], skills=services["skills"], tool_categories=services["tool_categories"],
            get_provider=providers.get, vision=vision,
        )
        runner = AgentRunner(
            factory=factory, conversation_files=conversation_files, settings=settings,
            browser_runtime=services["browser_runtime"], container_home=Path(config.virtual_computer.home_dir),
            max_parallel_tools=1,
        )
        services["agent_runtime"] = AgentRuntime(
            runner, resolve_profile=factory.resolve_profile, conversations=ConversationStore(conversation_files),
            artifacts=services["artifacts"], browser_runtime=services["browser_runtime"],
            integration_cache=services["integration_cache"],
            extensions=[GoalRunExtension(services["goal_store"], enabled=settings.goals_enabled)],
        )
    return services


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
