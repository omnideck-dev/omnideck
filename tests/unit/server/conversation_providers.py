"""Model providers for server tests that drive real agent runs."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from agent_core import get_execution_context
from agents import AgentProfile, AgentProfileStore
from llm import ChatMessage, ChatResponse
from providers import FakeProvider
from settings import SettingsFile

from tests.unit.server.support import StubProviders

AGENT_PROVIDER = "fake"
TITLE_PROVIDER = "titles"
CHAT = "/api/chat"


def use_test_agent(settings: SettingsFile, profiles: AgentProfileStore, **fields: Any) -> None:
    """Save an agent profile on the fake provider and make it the default agent."""
    profiles.save(AgentProfile(id="test", name="Test", provider=AGENT_PROVIDER, model="fake-model"))
    settings.save({"default_agent": "test", **fields})


async def send_chat(client, conversation_id: str, message: str = "hello"):
    """Send a chat message as the test agent and return the run's event stream."""
    response = await client.post(CHAT, json={"message": message, "conversation_id": conversation_id, "profile_id": "test"})
    assert response.status == 200, await response.text()
    return response


async def next_record(response) -> dict:
    """Read the next event record from a run's event stream."""
    async with asyncio.timeout(5):
        line = await response.content.readline()
    assert line, "the run's event stream ended"
    return json.loads(line)


async def remaining_records(response) -> list[dict]:
    """Read the run's event stream to its end."""
    async with asyncio.timeout(5):
        text = await response.text()
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def completion(records: list[dict]) -> str:
    """The status the root agent finished with."""
    return next(
        record["payload"]["status"] for record in records
        if record["payload"]["type"] == "agent_completed" and not record.get("depth")
    )


class HeldProvider(FakeProvider):
    """Answers like the fake provider, but holds each chat's model call until the test releases that chat.

    A stopped run is let through at once, so the run ends the way a stop ends a real model stream.
    """

    def __init__(self) -> None:
        super().__init__()
        self._released: dict[str, asyncio.Event] = {}
        self._waiting: dict[str, asyncio.Event] = {}
        self.requests: list[list[dict[str, Any]]] = []

    def _event(self, events: dict[str, asyncio.Event], conversation_id: str) -> asyncio.Event:
        return events.setdefault(conversation_id, asyncio.Event())

    def release(self, conversation_id: str) -> None:
        self._event(self._released, conversation_id).set()

    def hold(self, conversation_id: str) -> None:
        """Hold the chat's next model call again."""
        self._released.pop(conversation_id, None)
        self._waiting.pop(conversation_id, None)

    async def waiting(self, conversation_id: str, timeout: float = 5) -> None:
        """Wait until a model call for the chat is being held."""
        async with asyncio.timeout(timeout):
            await self._event(self._waiting, conversation_id).wait()

    async def chat_stream(self, **kwargs: Any):
        context = get_execution_context()
        assert context is not None
        self.requests.append(list(kwargs["messages"]))
        self._event(self._waiting, context.conversation_id).set()
        gates = {
            asyncio.create_task(self._event(self._released, context.conversation_id).wait()),
            asyncio.create_task(context.control.stop_event.wait()),
        }
        try:
            await asyncio.wait(gates, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for gate in gates:
                gate.cancel()
        async for chunk in super().chat_stream(**kwargs):
            yield chunk


class TitleModel:
    """Answers every title request with ``title`` and keeps the messages it received."""

    def __init__(self, title: str = "A Snappy Title", error: Exception | None = None) -> None:
        self.title = title
        self.error = error
        self.requests: list[list[dict[str, Any]]] = []

    async def chat(self, *, model: str, messages: list[dict[str, Any]], **kwargs: Any) -> ChatResponse:
        self.requests.append(messages)
        if self.error is not None:
            raise self.error
        return ChatResponse(message=ChatMessage(content=self.title), done_reason="stop")


def model_providers(agent: HeldProvider, titles: TitleModel | None = None) -> StubProviders:
    """Providers that answer the test agent with ``agent`` and title requests with ``titles``."""
    models: dict[str, Any] = {AGENT_PROVIDER: agent}
    if titles is not None:
        models[TITLE_PROVIDER] = titles
    return StubProviders(provider_for=models.__getitem__)
