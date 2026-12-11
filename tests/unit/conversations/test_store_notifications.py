"""Tests for chat change notifications from the conversation store."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from events import AgentEvent, IterationPayload, UserMessagePayload
from conversations import ConversationChange, ConversationFiles, EventsLogWriter

pytestmark = [pytest.mark.unit]


@pytest.fixture()
def files(tmp_path: Path) -> ConversationFiles:
    return ConversationFiles(tmp_path)


@pytest.fixture()
def changes(files: ConversationFiles) -> Iterator[list[ConversationChange]]:
    seen: list[ConversationChange] = []
    unsubscribe = files.subscribe_conversation_changes(seen.append)
    yield seen
    unsubscribe()


def _user_message(content: str, agent_id: str = "root.agent.1") -> AgentEvent:
    return AgentEvent(
        payload=UserMessagePayload(type="user_message", content=content), agent_id=agent_id, depth=0,
    )


def _started_chat(files: ConversationFiles, conversation_id: str = "chat") -> None:
    EventsLogWriter(files, conversation_id).handle_event(_user_message("Plan the reunion"))


def test_first_root_message_reports_the_new_chat_with_its_first_message(files, changes) -> None:
    _started_chat(files)

    assert len(changes) == 1
    change = changes[0]
    assert change.conversation_id == "chat" and change.archived is False
    assert change.summary is not None
    assert change.summary.first_message == "Plan the reunion" and change.summary.turn_count == 1


def test_each_root_turn_reports_the_new_turn_count(files, changes) -> None:
    writer = EventsLogWriter(files, "chat")
    writer.handle_event(_user_message("first"))
    writer.handle_event(_user_message("second"))

    assert [change.summary.turn_count for change in changes if change.summary] == [1, 2]


def test_sub_agent_messages_and_other_events_report_nothing(files, changes) -> None:
    writer = EventsLogWriter(files, "chat")
    writer.handle_event(_user_message("delegated", agent_id="root.agent.1.child.2"))
    writer.handle_event(AgentEvent(
        payload=IterationPayload(type="iteration", iteration_index=0, content="ok"), agent_id="root.agent.1",
    ))

    assert changes == []


def test_title_pin_and_folder_changes_report_the_updated_summary(files, changes) -> None:
    _started_chat(files)
    changes.clear()

    files.save_conversation_title("chat", "Reunion")
    files.save_conversation_pinned("chat", True)
    files.save_conversation_folder("chat", "family")

    summaries = [change.summary for change in changes]
    assert [s.title for s in summaries if s] == ["Reunion", "Reunion", "Reunion"]
    assert [s.pinned for s in summaries if s] == [False, True, False]
    assert summaries[-1] is not None and summaries[-1].folder_id == "family"


def test_profile_preview_and_skill_saves_report_nothing(files, changes) -> None:
    _started_chat(files)
    changes.clear()

    files.save_conversation_profile("chat", "assistant")
    files.save_preview_state("chat", {"tabs": []})

    assert changes == []


def test_ensure_conversation_reports_the_titled_chat_once(files, changes) -> None:
    files.ensure_conversation("goal-chat", title="Renew the passports", profile_id="assistant")

    assert len(changes) == 1
    assert changes[0].summary is not None and changes[0].summary.title == "Renew the passports"


def test_archive_and_restore_report_which_list_the_chat_belongs_to(files, changes) -> None:
    _started_chat(files)
    changes.clear()

    files.archive_conversation("chat")
    files.unarchive_conversation("chat")

    assert [(change.archived, change.summary is not None) for change in changes] == [(True, True), (False, True)]


def test_delete_reports_the_chat_as_gone(files, changes) -> None:
    _started_chat(files)
    changes.clear()

    files.delete_conversation("chat")

    assert changes == [ConversationChange(conversation_id="chat")]


def test_actions_on_missing_chats_report_nothing(files, changes) -> None:
    assert files.archive_conversation("ghost") is False
    assert files.unarchive_conversation("ghost") is False
    assert files.delete_conversation("ghost") is False
    assert changes == []


def test_nested_chats_such_as_routine_runs_are_never_reported(files, changes) -> None:
    EventsLogWriter(files, "routines/r1/run1/task1").handle_event(_user_message("Check the weather"))

    assert changes == []


def test_a_failing_observer_does_not_stop_the_others(files: ConversationFiles) -> None:
    def broken(_change: ConversationChange) -> None:
        raise RuntimeError("boom")

    seen: list[ConversationChange] = []
    stop_broken = files.subscribe_conversation_changes(broken)
    stop_seen = files.subscribe_conversation_changes(seen.append)
    try:
        _started_chat(files)
    finally:
        stop_broken()
        stop_seen()

    assert len(seen) == 1


def test_unsubscribed_observers_hear_nothing(files: ConversationFiles) -> None:
    seen: list[ConversationChange] = []
    files.subscribe_conversation_changes(seen.append)()

    _started_chat(files)

    assert seen == []
