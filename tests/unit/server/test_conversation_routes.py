"""Conversation session routes: resume, rename, pin, folders, archive, delete and titles."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from agent_runtime import RunSnapshot
from conversations import ConversationFiles, ConversationResumeState
from goals import GoalStore

pytestmark = pytest.mark.unit

SESSIONS = "/api/conversations/sessions"
FOLDERS = "/api/conversations/folders"


def _runtime() -> MagicMock:
    runtime = MagicMock()
    runtime.active_for_conversation.return_value = None
    runtime.close = AsyncMock()
    runtime.conversations.evict_conversation = AsyncMock()
    runtime.conversations.load_conversation_resume_state = AsyncMock()
    return runtime


def _seed(files: ConversationFiles, conv_id: str) -> None:
    """Create a minimal event log so the conversation exists on disk."""
    d = files.root / conv_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "events.jsonl").write_text(json.dumps({
        "id": f"evt_{conv_id}",
        "type": "agent_started",
        "timestamp": "2026-01-01T00:00:00",
        "conversation_id": conv_id,
        "agent_id": "root.test.1",
        "agent_name": "TEST",
        "parent_agent_id": None,
    }) + "\n")


def _running(runtime: MagicMock, run_id: str = "run-1", last_seq: int = 0, sequences: dict | None = None):
    handle = runtime.active_for_conversation.return_value = MagicMock()
    handle.run_id = run_id
    handle.snapshot.return_value = RunSnapshot(
        status="running", run_id=run_id, conversation_id="conversation-1", last_seq=last_seq,
    )
    handle.sequence_for_event.side_effect = (sequences or {}).get
    return handle


@pytest.fixture
def runtime():
    return _runtime()


@pytest.fixture
def goals(conversation_files):
    return GoalStore(conversation_files.root)


@pytest.fixture
def title():
    return AsyncMock(return_value="A Snappy Title")


@pytest.fixture
async def client(start_server, runtime, goals, title):
    return await start_server(agent_runtime=runtime, goal_store=goals, generate_title=title)


def _resume_state(events: list[dict], **fields) -> ConversationResumeState:
    return ConversationResumeState(**{
        "events": events, "browser_tabs": [], "terminal": {}, "preview_state": {}, "profile_id": None, **fields,
    })


# ── Resume ──────────────────────────────────────────────────────────


async def test_resume_route_returns_workspace_sidecars(client, runtime, conversation_files) -> None:
    _seed(conversation_files, "conversation-1")
    runtime.conversations.load_conversation_resume_state.return_value = _resume_state(
        [{"id": "event-1", "type": "agent_started"}],
        browser_tabs=[{"tab_id": 1, "agent_id": "root-1"}],
        terminal={"root-1": [{"cmd_id": "command-1"}]},
        preview_state={"active_tab": "browser"},
        profile_id="general",
    )
    body = await (await client.post(f"{SESSIONS}/conversation-1/resume")).json()
    assert "messages" not in body
    assert body["events"] == [{"id": "event-1", "type": "agent_started"}]
    assert body["browser_tabs"] == [{"tab_id": 1, "agent_id": "root-1"}]
    assert body["terminal"] == {"root-1": [{"cmd_id": "command-1"}]}
    assert body["active_run"] is None
    runtime.conversations.load_conversation_resume_state.assert_awaited_once_with("conversation-1")


async def test_resume_route_returns_404_for_unknown_conversation(client, runtime) -> None:
    assert (await client.post(f"{SESSIONS}/missing/resume")).status == 404
    runtime.conversations.load_conversation_resume_state.assert_not_awaited()


async def test_resume_route_returns_active_run_at_persisted_cursor(client, runtime) -> None:
    """The cursor identifies the newest snapshot event from the active run."""
    runtime.conversations.load_conversation_resume_state.return_value = _resume_state([
        {"id": "old-event", "type": "iteration", "timestamp": "2026-01-01T00:00:00+00:00"},
        {"id": "run-started", "type": "agent_started", "timestamp": "2026-01-01T00:00:01+00:00"},
        {"id": "run-user", "type": "user_message", "timestamp": "2026-01-01T00:00:02+00:00"},
    ], profile_id="general")
    _running(runtime, last_seq=8, sequences={"run-user": 3, "run-started": 1})
    body = await (await client.post(f"{SESSIONS}/conversation-1/resume")).json()
    assert body["active_run"] == {"run_id": "run-1", "status": "running", "last_seq": 8, "resume_after_seq": 3}


async def test_resume_route_returns_active_run_before_first_persisted_event(client, runtime) -> None:
    """A just-reserved run is discoverable with a cursor of zero."""
    runtime.conversations.load_conversation_resume_state.return_value = _resume_state([])
    _running(runtime, run_id="run-new")
    body = await (await client.post(f"{SESSIONS}/conversation-new/resume")).json()
    assert body["active_run"]["run_id"] == "run-new"
    assert body["active_run"]["resume_after_seq"] == 0


# ── Rename / pin ────────────────────────────────────────────────────


async def _patch(client, conversation_id: str, body):
    return await client.patch(f"{SESSIONS}/{conversation_id}", json=body)


async def test_rename(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    assert (await _patch(client, "c1", {"title": "Renamed"})).status == 204
    assert conversation_files.load_conversation_metadata("c1")["title"] == "Renamed"


async def test_rename_trims_and_caps_length(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    await _patch(client, "c1", {"title": "   " + "x" * 80 + "   "})
    assert conversation_files.load_conversation_metadata("c1")["title"] == "x" * 50


async def test_blank_title_is_persisted(client, conversation_files) -> None:
    """A blank title is stored; the UI renders the first-message fallback."""
    _seed(conversation_files, "c1")
    assert (await _patch(client, "c1", {"title": "   "})).status == 204
    assert conversation_files.load_conversation_metadata("c1")["title"] == ""


async def test_pin(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    assert (await _patch(client, "c1", {"pinned": True})).status == 204
    assert conversation_files.load_conversation_metadata("c1")["pinned"] is True


async def test_rename_and_pin_together(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    await _patch(client, "c1", {"title": "Both", "pinned": True})
    meta = conversation_files.load_conversation_metadata("c1")
    assert meta["title"] == "Both"
    assert meta["pinned"] is True


async def test_missing_conversation_404(client, conversation_files) -> None:
    assert (await _patch(client, "ghost", {"title": "x"})).status == 404
    assert conversation_files.load_conversation_metadata("ghost") == {}


@pytest.mark.parametrize("body", [["not", "a", "dict"], {"pinned": "yes"}, {"title": 123}])
async def test_invalid_update_body_400(client, body, conversation_files) -> None:
    _seed(conversation_files, "c1")
    assert (await _patch(client, "c1", body)).status == 400


# ── Folders ─────────────────────────────────────────────────────────


async def test_create_folder(client, conversation_files) -> None:
    resp = await client.post(FOLDERS, json={"name": "Work"})
    assert resp.status == 201
    body = await resp.json()
    assert body["name"] == "Work"
    assert body["id"]
    assert [f.name for f in conversation_files.list_folders()] == ["Work"]


async def test_create_folder_blank_name_400(client) -> None:
    assert (await client.post(FOLDERS, json={"name": "  "})).status == 400


async def test_list_folders(client, conversation_files) -> None:
    conversation_files.create_folder("Work")
    conversation_files.create_folder("Play")
    resp = await client.get(FOLDERS)
    assert resp.status == 200
    assert [f["name"] for f in await resp.json()] == ["Work", "Play"]


async def test_update_folder_renames(client, conversation_files) -> None:
    folder = conversation_files.create_folder("Draft")
    resp = await client.patch(f"{FOLDERS}/{folder.id}", json={"name": "Final"})
    assert resp.status == 200
    assert (await resp.json())["name"] == "Final"


async def test_update_folder_missing_404(client) -> None:
    assert (await client.patch(f"{FOLDERS}/nope", json={"name": "x"})).status == 404


async def test_update_folder_sets_icon(client, conversation_files) -> None:
    folder = conversation_files.create_folder("Work")
    resp = await client.patch(f"{FOLDERS}/{folder.id}", json={"icon": "bi-briefcase"})
    assert resp.status == 200
    assert (await resp.json())["icon"] == "bi-briefcase"


async def test_update_folder_bad_icon_400(client, conversation_files) -> None:
    folder = conversation_files.create_folder("Work")
    assert (await client.patch(f"{FOLDERS}/{folder.id}", json={"icon": "bi-x' onload=alert(1)"})).status == 400


async def test_delete_folder_unfiles_members(client, conversation_files) -> None:
    folder = conversation_files.create_folder("Work")
    _seed(conversation_files, "c1")
    conversation_files.save_conversation_folder("c1", folder.id)
    assert (await client.delete(f"{FOLDERS}/{folder.id}")).status == 204
    assert conversation_files.list_folders() == []
    assert conversation_files.load_conversation_metadata("c1")["folder_id"] is None


async def test_delete_folder_missing_404(client) -> None:
    assert (await client.delete(f"{FOLDERS}/nope")).status == 404


async def test_patch_conversation_files_into_folder(client, conversation_files) -> None:
    folder = conversation_files.create_folder("Work")
    _seed(conversation_files, "c1")
    assert (await _patch(client, "c1", {"folder_id": folder.id})).status == 204
    assert conversation_files.load_conversation_metadata("c1")["folder_id"] == folder.id


async def test_patch_conversation_unknown_folder_400(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    assert (await _patch(client, "c1", {"folder_id": "ghost"})).status == 400
    assert "folder_id" not in conversation_files.load_conversation_metadata("c1")


async def test_patch_conversation_clears_folder(client, conversation_files) -> None:
    folder = conversation_files.create_folder("Work")
    _seed(conversation_files, "c1")
    conversation_files.save_conversation_folder("c1", folder.id)
    assert (await _patch(client, "c1", {"folder_id": None})).status == 204
    assert conversation_files.load_conversation_metadata("c1")["folder_id"] is None


# ── Archive / delete ────────────────────────────────────────────────


async def test_archive_moves_conversation_and_releases_live_resources(client, runtime, conversation_files) -> None:
    _seed(conversation_files, "c1")
    assert (await client.post(f"{SESSIONS}/c1/archive")).status == 204
    assert conversation_files.conversation_exists("c1") is False
    assert [s.conversation_id for s in conversation_files.list_archived_conversations()] == ["c1"]
    runtime.conversations.evict_conversation.assert_awaited_once_with("c1")


async def test_archive_missing_404(client) -> None:
    assert (await client.post(f"{SESSIONS}/ghost/archive")).status == 404


@pytest.mark.parametrize("method,path,verb", [
    ("post", "/c1/archive", "archiving"), ("delete", "/c1", "deleting"),
])
async def test_archive_or_delete_while_running_409(client, runtime, method, path, verb, conversation_files) -> None:
    """Storage cannot move while its run is still writing."""
    _seed(conversation_files, "c1")
    runtime.active_for_conversation.return_value = object()
    resp = await getattr(client, method)(SESSIONS + path)
    assert resp.status == 409
    assert await resp.json() == {"error": f"This conversation is still running. Stop it before {verb}."}
    assert conversation_files.conversation_exists("c1") is True
    assert conversation_files.list_archived_conversations() == []


async def test_unarchive_restores_conversation(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    await client.post(f"{SESSIONS}/c1/archive")
    assert (await client.post(f"{SESSIONS}/c1/unarchive")).status == 204
    assert conversation_files.conversation_exists("c1") is True
    assert conversation_files.list_archived_conversations() == []


async def test_unarchive_missing_404(client) -> None:
    assert (await client.post(f"{SESSIONS}/ghost/unarchive")).status == 404


async def test_list_archived(client, conversation_files) -> None:
    _seed(conversation_files, "c1")
    await client.post(f"{SESSIONS}/c1/archive")
    resp = await client.get("/api/conversations/archived")
    assert resp.status == 200
    assert [row["conversation_id"] for row in await resp.json()] == ["c1"]


async def test_delete_releases_live_conversation_resources(client, runtime, conversation_files) -> None:
    _seed(conversation_files, "c1")
    assert (await client.delete(f"{SESSIONS}/c1")).status == 204
    assert conversation_files.conversation_exists("c1") is False
    runtime.conversations.evict_conversation.assert_awaited_once_with("c1")


@pytest.mark.parametrize("method,path", [("delete", "/c1"), ("post", "/c1/archive")])
async def test_delete_and_archive_with_a_goal_run_return_409_with_the_goal_sentence(
    client, runtime, goals, method, path, conversation_files,
) -> None:
    _seed(conversation_files, "c1")
    runtime.active_for_conversation.return_value = object()
    goals.create("c1", "Plan the reunion")
    resp = await getattr(client, method)(SESSIONS + path)
    assert resp.status == 409
    assert await resp.json() == {"error": "This chat's goal is working. Pause the goal first, then try again."}
    assert conversation_files.conversation_exists("c1") is True


async def test_delete_of_a_goal_chat_leaves_no_goal_file_and_clears_memory(client, goals, conversation_files) -> None:
    _seed(conversation_files, "c1")
    goals.create("c1", "Plan the reunion")
    assert (await client.delete(f"{SESSIONS}/c1")).status == 204
    assert goals.current("c1") is None and goals.due() == [] and goals.latest_goals() == []
    assert not (conversation_files.root / "c1").exists()


async def test_archive_then_restore_leaves_the_goal_paused_and_open(client, goals, conversation_files) -> None:
    _seed(conversation_files, "c1")
    goal = goals.create("c1", "Plan the reunion")
    assert (await client.post(f"{SESSIONS}/c1/archive")).status == 204
    assert goals.current("c1") is None
    assert (await client.post(f"{SESSIONS}/c1/unarchive")).status == 204
    restored = goals.current("c1")
    assert restored is not None and restored.id == goal.id and restored.paused
    assert goals.due() == []


def test_archived_chat_error_says_restore_first(conversation_files) -> None:
    _seed(conversation_files, "c1")
    conversation_files.archive_conversation("c1")
    with pytest.raises(ValueError, match="This conversation is archived. Restore it first."):
        conversation_files.ensure_conversation("c1", title="Plan", profile_id="assistant")


# ── Title generation ────────────────────────────────────────────────


async def _generate(client, body):
    return await client.post(f"{SESSIONS}/c1/title", json=body)


async def test_title_is_generated_saved_and_returned(client, title, conversation_files) -> None:
    resp = await _generate(client, {"first_message": "how do I flush the muxer"})
    assert resp.status == 200
    assert (await resp.json())["title"] == "A Snappy Title"
    assert conversation_files.load_conversation_metadata("c1")["title"] == "A Snappy Title"
    title.assert_awaited_once_with("how do I flush the muxer")


async def test_existing_title_is_returned_not_regenerated(client, title, conversation_files) -> None:
    conversation_files.save_conversation_title("c1", "User Named This")
    resp = await _generate(client, {"first_message": "hello"})
    assert resp.status == 200
    assert (await resp.json())["title"] == "User Named This"
    assert conversation_files.load_conversation_metadata("c1")["title"] == "User Named This"
    title.assert_not_awaited()


@pytest.mark.parametrize("body", [{"first_message": "   "}, {}, ["nope"]])
async def test_title_needs_a_first_message_400(client, title, body) -> None:
    assert (await _generate(client, body)).status == 400
    title.assert_not_awaited()


async def test_title_generation_failure_502_writes_nothing(client, title, conversation_files) -> None:
    title.side_effect = RuntimeError("model unavailable")
    resp = await _generate(client, {"first_message": "hello"})
    assert resp.status == 502
    assert conversation_files.load_conversation_metadata("c1") == {}
