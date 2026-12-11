"""Unit tests for conversation persistence store."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conversations import ConversationFiles

pytestmark = pytest.mark.unit


@pytest.fixture()
def files(tmp_path: Path) -> ConversationFiles:
    return ConversationFiles(tmp_path)


def _seed_events_jsonl(
    conv_dir: Path, conv_id: str, messages: list[dict],
) -> None:
    """Write an events.jsonl whose root-agent user_message events match
    the supplied message list."""
    agent_id = "root.test.1"
    d = conv_dir / conv_id
    d.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({
        "id": f"evt_{conv_id}_started", "type": "agent_started",
        "timestamp": "2026-01-01T00:00:00",
        "conversation_id": conv_id, "agent_id": agent_id,
        "agent_name": "TEST", "parent_agent_id": None,
    })]
    for i, m in enumerate(messages, start=1):
        if m.get("role") != "user":
            continue
        lines.append(json.dumps({
            "id": f"evt_{conv_id}_{i}", "type": "user_message",
            "timestamp": f"2026-01-01T00:00:{i:02d}",
            "conversation_id": conv_id, "agent_id": agent_id,
            "content": m.get("content", ""), "attachments": [],
        }))
    (d / "events.jsonl").write_text("\n".join(lines) + "\n")


def test_list_conversations(files: ConversationFiles) -> None:
    """List conversations from subdirectories.

    Recognition is based on ``events.jsonl`` presence; turn count
    and first message are derived from root-agent ``user_message``
    events.
    """
    _seed_events_jsonl(files.root, "conv-1", [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
        {"role": "user", "content": "bye"},
    ])
    _seed_events_jsonl(files.root, "conv-2", [
        {"role": "user", "content": "search for flights"},
    ])

    summaries = files.list_conversations()
    assert len(summaries) == 2
    by_id = {s.conversation_id: s for s in summaries}
    assert by_id["conv-1"].turn_count == 2
    assert by_id["conv-1"].first_message == "hello"
    assert by_id["conv-2"].turn_count == 1


def test_list_empty(files: ConversationFiles) -> None:
    """Listing with no conversations returns empty list."""
    assert files.list_conversations() == []


def test_started_at_is_first_event_timestamp_not_file_mtime(
    files: ConversationFiles,
) -> None:
    """started_at must come from the first event in events.jsonl, not
    the file's mtime. mtime advances every time we append a new event,
    which would dump every active conversation into the Today bucket.
    """
    _seed_events_jsonl(files.root, "old-conv", [
        {"role": "user", "content": "hi"},
    ])
    # Touch the file far into the future to simulate recent activity
    # on an old conversation. The summary should still report the
    # first event's timestamp, not now.
    import os
    future = 9999999999  # year ~2286
    os.utime(
        files.root / "old-conv" / "events.jsonl",
        (future, future),
    )
    summaries = files.list_conversations()
    # First event in events.jsonl is the agent_started at :00; the
    # first user_message follows at :01. started_at is the very first
    # event timestamp.
    assert summaries[0].started_at == "2026-01-01T00:00:00"


def test_recency_sort_uses_first_event_timestamp(
    files: ConversationFiles,
) -> None:
    """Sort is by first event timestamp descending, regardless of
    which file was written last."""
    _seed_events_jsonl(files.root, "old", [
        {"role": "user", "content": "old"},
    ])
    # Override "old" conv to be earlier. started_at is the FIRST event
    # (the agent_started at :00), so shift the whole date — shifting
    # only the user_message (:01) would leave both convs tied on
    # started_at and the sort order would be arbitrary.
    old_path = files.root / "old" / "events.jsonl"
    old_path.write_text(old_path.read_text().replace(
        "2026-01-01", "2025-01-01",
    ))
    _seed_events_jsonl(files.root, "new", [
        {"role": "user", "content": "new"},
    ])
    ids = [s.conversation_id for s in files.list_conversations()]
    assert ids == ["new", "old"]


def test_delete(files: ConversationFiles) -> None:
    """Delete removes the entire conversation directory."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    assert files.delete_conversation("conv-1") is True
    assert not (files.root / "conv-1").exists()


def test_delete_nonexistent(files: ConversationFiles) -> None:
    """Deleting a missing conversation returns False."""
    assert files.delete_conversation("nope") is False


def test_archive_removes_from_active_list(files: ConversationFiles) -> None:
    """An archived conversation drops out of the active listing."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    _seed_events_jsonl(files.root, "conv-2", [{"role": "user", "content": "yo"}])
    assert files.archive_conversation("conv-1") is True

    active_ids = {s.conversation_id for s in files.list_conversations()}
    assert active_ids == {"conv-2"}


def test_archived_appears_in_archived_list(files: ConversationFiles) -> None:
    """An archived conversation surfaces in the archived listing."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.archive_conversation("conv-1")

    archived = files.list_archived_conversations()
    assert [s.conversation_id for s in archived] == ["conv-1"]
    assert archived[0].first_message == "hi"


def test_archived_dir_not_listed_as_conversation(files: ConversationFiles) -> None:
    """The reserved archive folder is never treated as a conversation."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.archive_conversation("conv-1")
    # The active list is empty even though the _archived dir exists on disk.
    assert files.list_conversations() == []


def test_archive_preserves_metadata(files: ConversationFiles) -> None:
    """Title and pinned flag travel with the archived conversation."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_title("conv-1", "My Title")
    files.save_conversation_pinned("conv-1", True)
    files.archive_conversation("conv-1")

    archived = files.list_archived_conversations()[0]
    assert archived.title == "My Title"
    assert archived.pinned is True


def test_unarchive_restores_to_active_list(files: ConversationFiles) -> None:
    """Restoring moves a conversation back into the active listing."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.archive_conversation("conv-1")
    assert files.unarchive_conversation("conv-1") is True

    assert [s.conversation_id for s in files.list_conversations()] == ["conv-1"]
    assert files.list_archived_conversations() == []
    assert files.conversation_exists("conv-1") is True


def test_archive_missing_returns_false(files: ConversationFiles) -> None:
    """Archiving an unknown conversation returns False."""
    assert files.archive_conversation("nope") is False


def test_unarchive_missing_returns_false(files: ConversationFiles) -> None:
    """Restoring an unknown archived conversation returns False."""
    assert files.unarchive_conversation("nope") is False


def test_delete_removes_archived_conversation(files: ConversationFiles) -> None:
    """Delete also reaches conversations that have been archived."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.archive_conversation("conv-1")
    assert files.delete_conversation("conv-1") is True
    assert files.list_archived_conversations() == []


def test_no_folder_by_default(files: ConversationFiles) -> None:
    """A conversation has no folder unless one is set."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    assert files.list_conversations()[0].folder_id is None


def test_folder_id_round_trips_through_listing(files: ConversationFiles) -> None:
    """A saved folder_id surfaces on the listing summary."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_folder("conv-1", "folder-abc")
    assert files.list_conversations()[0].folder_id == "folder-abc"


def test_folder_clear_returns_to_none(files: ConversationFiles) -> None:
    """Passing None removes the conversation from its folder."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_folder("conv-1", "folder-abc")
    files.save_conversation_folder("conv-1", None)
    assert files.list_conversations()[0].folder_id is None


def test_folder_preserves_other_metadata(files: ConversationFiles) -> None:
    """Filing into a folder merges into existing metadata."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_title("conv-1", "My Title")
    files.save_conversation_folder("conv-1", "folder-abc")

    meta = files.load_conversation_metadata("conv-1")
    assert meta["title"] == "My Title"
    assert meta["folder_id"] == "folder-abc"


def test_filing_into_folder_unpins(files: ConversationFiles) -> None:
    """Filing a pinned conversation into a folder clears the pinned flag —
    a folder and a pin are mutually exclusive homes."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_pinned("conv-1", True)
    files.save_conversation_folder("conv-1", "folder-abc")

    summary = files.list_conversations()[0]
    assert summary.folder_id == "folder-abc"
    assert summary.pinned is False


def test_removing_from_folder_leaves_pin_untouched(files: ConversationFiles) -> None:
    """Clearing the folder (None) doesn't touch the pinned flag."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_pinned("conv-1", True)
    files.save_conversation_folder("conv-1", None)
    assert files.list_conversations()[0].pinned is True


def test_clear_folder_from_conversations(files: ConversationFiles) -> None:
    """Clearing a folder unfiles exactly the conversations in it."""
    for cid in ("conv-1", "conv-2", "conv-3"):
        _seed_events_jsonl(files.root, cid, [{"role": "user", "content": "hi"}])
    files.save_conversation_folder("conv-1", "folder-abc")
    files.save_conversation_folder("conv-2", "folder-abc")
    files.save_conversation_folder("conv-3", "folder-xyz")

    cleared = files.clear_folder_from_conversations("folder-abc")
    assert cleared == 2
    by_id = {s.conversation_id: s for s in files.list_conversations()}
    assert by_id["conv-1"].folder_id is None
    assert by_id["conv-2"].folder_id is None
    assert by_id["conv-3"].folder_id == "folder-xyz"


def test_exists_after_seed(files: ConversationFiles) -> None:
    """A conversation with a persisted event log reports as existing."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    assert files.conversation_exists("conv-1") is True


def test_missing(files: ConversationFiles) -> None:
    """An unknown conversation does not exist."""
    assert files.conversation_exists("nope") is False


def test_metadata_only_does_not_count(files: ConversationFiles) -> None:
    """Metadata without an event log is not a real conversation."""
    files.save_conversation_title("ghost", "orphan")
    assert files.conversation_exists("ghost") is False


def test_unpinned_by_default(files: ConversationFiles) -> None:
    """Conversations are not pinned unless flagged."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    assert files.list_conversations()[0].pinned is False


def test_pinned_flag_round_trips_through_listing(files: ConversationFiles) -> None:
    """A saved pinned flag surfaces on the listing summary."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_pinned("conv-1", True)
    assert files.list_conversations()[0].pinned is True


def test_pin_preserves_title(files: ConversationFiles) -> None:
    """Pinning merges into existing metadata rather than clobbering it."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_title("conv-1", "My Title")
    files.save_conversation_pinned("conv-1", True)

    meta = files.load_conversation_metadata("conv-1")
    assert meta["title"] == "My Title"
    assert meta["pinned"] is True


def test_unpin_after_pin(files: ConversationFiles) -> None:
    """A conversation can be unpinned again."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.save_conversation_pinned("conv-1", True)
    files.save_conversation_pinned("conv-1", False)
    assert files.list_conversations()[0].pinned is False


def test_no_profile_by_default(files: ConversationFiles) -> None:
    """A conversation without a saved profile returns None."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    assert files.load_conversation_profile("conv-1") is None


def test_profile_round_trips(files: ConversationFiles) -> None:
    """A saved profile id loads back unchanged."""
    files.save_conversation_profile("conv-1", "research")
    assert files.load_conversation_profile("conv-1") == "research"


def test_latest_profile_wins(files: ConversationFiles) -> None:
    """Switching profiles mid-conversation persists the newest pick."""
    files.save_conversation_profile("conv-1", "research")
    files.save_conversation_profile("conv-1", "creative")
    assert files.load_conversation_profile("conv-1") == "creative"


def test_profile_preserves_other_metadata(files: ConversationFiles) -> None:
    """Saving a profile merges into existing metadata rather than clobbering it."""
    files.save_conversation_title("conv-1", "My Title")
    files.save_conversation_profile("conv-1", "research")

    meta = files.load_conversation_metadata("conv-1")
    assert meta["title"] == "My Title"
    assert meta["profile_id"] == "research"


def test_ensure_conversation_creates_titled_empty_chat(files: ConversationFiles) -> None:
    """A reserved chat has an empty event log, a capped title, and its profile."""
    files.ensure_conversation("goal-chat", title="x" * 80, profile_id="assistant")

    assert files.conversation_exists("goal-chat") is True
    assert files.load_events("goal-chat") == []
    assert files.load_conversation_metadata("goal-chat")["title"] == "x" * 50
    assert files.load_conversation_profile("goal-chat") == "assistant"


def test_ensure_conversation_keeps_an_existing_title(files: ConversationFiles) -> None:
    """Reserving an already-titled chat does not overwrite the title."""
    files.save_conversation_title("conv-1", "Kept")
    files.ensure_conversation("conv-1", title="New", profile_id="assistant")
    assert files.load_conversation_metadata("conv-1")["title"] == "Kept"


def test_ensure_conversation_refuses_archived_chat(files: ConversationFiles) -> None:
    """An archived chat must be restored before it can run again."""
    _seed_events_jsonl(files.root, "conv-1", [{"role": "user", "content": "hi"}])
    files.archive_conversation("conv-1")
    with pytest.raises(ValueError, match="archived"):
        files.ensure_conversation("conv-1", title="t", profile_id="p")


def test_load_events_skips_malformed_lines(files: ConversationFiles) -> None:
    """A corrupted line does not hide the rest of the log."""
    d = files.conversation_dir("conv-1")
    d.mkdir(parents=True)
    (d / "events.jsonl").write_text('{"type": "a"}\nnot json\n\n{"type": "b"}\n')
    assert [e["type"] for e in files.load_events("conv-1")] == ["a", "b"]


def test_load_events_missing_returns_empty(files: ConversationFiles) -> None:
    assert files.load_events("nope") == []


def test_loaded_skills_round_trip(files: ConversationFiles) -> None:
    files.save_loaded_skills("conv-1", frozenset({"web", "coder"}))
    assert files.load_conversation_metadata("conv-1")["loaded_skills"] == ["coder", "web"]
    assert files.load_loaded_skills("conv-1") == {"coder", "web"}


def test_preview_state_round_trip(files: ConversationFiles) -> None:
    assert files.load_preview_state("conv-1") == {}
    files.save_preview_state("conv-1", {"tabs": ["a"]})
    assert files.load_preview_state("conv-1") == {"tabs": ["a"]}


def test_nested_conversation_delete_prunes_empty_parents(files: ConversationFiles) -> None:
    """Deleting a nested chat removes folders it leaves empty, but keeps the root."""
    _seed_events_jsonl(files.root, "routines/r1/run1", [{"role": "user", "content": "hi"}])
    assert files.delete_conversation("routines/r1/run1") is True
    assert not (files.root / "routines").exists()
    assert files.root.is_dir()
