"""Chat list changes on the activity stream."""

from __future__ import annotations

import pytest

from tests.held_provider import HeldProvider
from tests.unit.server.conversation_providers import (
    model_providers, remaining_records, send_chat, use_test_agent,
)
from tests.unit.server.support import ActivityStream

pytestmark = [pytest.mark.unit]

SESSIONS = "/api/conversations/sessions"


async def test_connecting_sends_a_resync_after_the_run_snapshot(start_server) -> None:
    stream = await ActivityStream.open(await start_server())
    assert (await stream.next())["type"] == "run_snapshot"
    assert await stream.next() == {"type": "conversation_resync"}


async def test_chat_changes_reach_the_stream_as_they_happen(start_server, settings, profiles) -> None:
    use_test_agent(settings, profiles)
    model = HeldProvider()
    model.release("chat")
    client = await start_server(providers=model_providers(model))
    stream = await ActivityStream.open(client)
    await stream.next()
    await stream.next()
    runs = ("run_started", "run_finished")

    await remaining_records(await send_chat(client, "chat", "Plan the reunion"))
    created = await stream.next(skip=runs)
    assert created["type"] == "conversation_changed" and created["archived"] is False
    assert created["conversation"]["conversation_id"] == "chat"
    assert created["conversation"]["first_message"] == "Plan the reunion"

    assert (await client.patch(f"{SESSIONS}/chat", json={"title": "Reunion"})).status == 204
    assert (await stream.next(skip=runs))["conversation"]["title"] == "Reunion"

    assert (await client.post(f"{SESSIONS}/chat/archive")).status == 204
    archived = await stream.next(skip=runs)
    assert archived["archived"] is True and archived["conversation"]["title"] == "Reunion"

    assert (await client.delete(f"{SESSIONS}/chat")).status == 204
    assert await stream.next(skip=runs) == {"type": "conversation_removed", "conversation_id": "chat"}
