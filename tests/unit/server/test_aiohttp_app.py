"""Input validation at the agent-run API edge, and the browser app's entry files.

The chat and stop endpoints must reject requests without a ``conversation_id``
instead of silently falling back to a shared "default" conversation.
"""

from __future__ import annotations

import pytest

from tests.held_provider import HeldProvider
from tests.unit.server.conversation_providers import (
    completion, model_providers, remaining_records, send_chat, use_test_agent,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("body", [
    {"message": "hi", "profile_id": "omnideck"},
    {"message": "hi", "profile_id": "omnideck", "conversation_id": None},
    {"message": "hi", "profile_id": "omnideck", "conversation_id": ""},
])
async def test_chat_without_a_conversation_id_returns_400(start_server, body) -> None:
    client = await start_server()
    response = await client.post("/api/chat", json=body)
    assert response.status == 400
    assert (await response.json())["error"] == "conversation_id is required."


async def test_chat_with_a_blank_message_returns_400(start_server) -> None:
    client = await start_server()
    response = await client.post("/api/chat", json={
        "message": "   ", "profile_id": "omnideck", "conversation_id": "abc",
    })
    assert response.status == 400
    assert (await response.json())["error"] == "Message field is required."


@pytest.mark.parametrize("query", ["", "?conversation_id="])
async def test_stop_without_a_conversation_id_returns_400(start_server, query) -> None:
    client = await start_server()
    response = await client.post("/api/chat/stop" + query)
    assert response.status == 400
    assert (await response.json())["error"] == "conversation_id is required."


async def test_stop_ends_the_conversation_run_the_runtime_owns(start_server, settings, profiles) -> None:
    use_test_agent(settings, profiles)
    model = HeldProvider()
    client = await start_server(providers=model_providers(model))
    run = await send_chat(client, "conversation-1")
    await model.waiting("conversation-1")

    response = await client.post("/api/chat/stop?conversation_id=conversation-1")

    assert response.status == 200
    assert completion(await remaining_records(run)) == "stopped"


async def test_run_events_rejects_a_cursor_that_is_not_an_integer(start_server) -> None:
    client = await start_server()
    response = await client.get("/api/chat/runs/run-1/events?after=later")
    assert response.status == 400


async def test_run_events_for_a_finished_or_unknown_run_returns_404(start_server) -> None:
    client = await start_server()
    response = await client.get("/api/chat/runs/run-1/events?after=3")
    assert response.status == 404
