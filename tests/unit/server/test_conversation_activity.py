"""Chat list changes on the activity stream."""

from __future__ import annotations

import pytest

from events import AgentEvent, UserMessagePayload
from conversations import ConversationFiles, EventsLogWriter

from tests.unit.server.support import ActivityStream

pytestmark = [pytest.mark.unit]


def _start_chat(files: ConversationFiles, conversation_id: str, content: str) -> None:
    EventsLogWriter(files, conversation_id).handle_event(AgentEvent(
        payload=UserMessagePayload(type="user_message", content=content), agent_id="root.agent.1",
    ))


async def test_connecting_sends_a_resync_after_the_run_snapshot(start_server) -> None:
    stream = await ActivityStream.open(await start_server())
    assert (await stream.next())["type"] == "run_snapshot"
    assert await stream.next() == {"type": "conversation_resync"}


async def test_chat_changes_reach_the_stream_as_they_happen(start_server, conversation_files) -> None:
    stream = await ActivityStream.open(await start_server())
    await stream.next()
    await stream.next()

    _start_chat(conversation_files, "chat", "Plan the reunion")
    created = await stream.next()
    assert created["type"] == "conversation_changed" and created["archived"] is False
    assert created["conversation"]["conversation_id"] == "chat"
    assert created["conversation"]["first_message"] == "Plan the reunion"

    conversation_files.save_conversation_title("chat", "Reunion")
    assert (await stream.next())["conversation"]["title"] == "Reunion"

    conversation_files.archive_conversation("chat")
    archived = await stream.next()
    assert archived["archived"] is True and archived["conversation"]["title"] == "Reunion"

    conversation_files.delete_conversation("chat")
    assert await stream.next() == {"type": "conversation_removed", "conversation_id": "chat"}
