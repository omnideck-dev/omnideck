"""Model providers for server tests that drive real agent runs."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from agents import AgentProfile, AgentProfileStore
from providers import ChatMessage, ChatResponse
from settings import SettingsFile

from tests.fake_llm_server import MODEL_PROVIDER
from tests.provider_clients import ListsNoModels
from tests.unit.server.held_chats import HeldChats

TITLE_MODEL = "small"
CHAT = "/api/chat"


def use_test_agent(settings: SettingsFile, profiles: AgentProfileStore, **fields: Any) -> None:
    """Save an agent profile on the fake model server and make it the default agent."""
    profiles.save(AgentProfile(id="test", name="Test", provider=MODEL_PROVIDER, model="fake-model"))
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


class TitleModel(ListsNoModels):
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


class AgentAndTitleModels(ListsNoModels):
    def __init__(self, agent: HeldChats, titles: TitleModel) -> None:
        self._agent = agent
        self._titles = titles

    async def chat(self, *, model: str, **kwargs: Any) -> ChatResponse:
        return await (self._titles if model == TITLE_MODEL else self._agent).chat(model=model, **kwargs)

    async def chat_stream(self, **kwargs: Any):
        async for chunk in self._agent.chat_stream(**kwargs):
            yield chunk
