"""Conversation session routes: resume, rename, pin, folders, archive, delete and titles."""

from __future__ import annotations

import json

import pytest

from conversations import ConversationFiles
from goals import GoalStore

from tests.held_provider import HeldProvider
from tests.unit.server.conversation_providers import (
    TITLE_PROVIDER, TitleModel, model_providers, next_record, remaining_records, send_chat,
    use_test_agent,
)
from tests.unit.server.support import ActivityStream

pytestmark = pytest.mark.unit

SESSIONS = "/api/conversations/sessions"
FOLDERS = "/api/conversations/folders"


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


@pytest.fixture
def model():
    return HeldProvider()


@pytest.fixture
def title():
    return TitleModel()


@pytest.fixture
def start_app(start_server, settings, profiles, model, title):
    """Start the app with the test agent and a title model. Goals saved before this call are loaded."""
    use_test_agent(settings, profiles, title_provider=TITLE_PROVIDER, title_model="small")

    async def start():
        return await start_server(providers=model_providers(model, title))

    return start


@pytest.fixture
async def client(start_app):
    return await start_app()


async def _hold_run(client, model: HeldProvider, conversation_id: str):
    """Start a chat whose model call stays open, and return its event stream."""
    run = await send_chat(client, conversation_id)
    await model.waiting(conversation_id)
    return run


async def _goal(client, conversation_id: str) -> dict | None:
    response = await client.get(f"{SESSIONS}/{conversation_id}/goal")
    assert response.status == 200
    return (await response.json())["goal"]


# ── Resume ──────────────────────────────────────────────────────────


async def test_resume_route_returns_workspace_sidecars(client, conversation_files) -> None:
    _seed(conversation_files, "conversation-1")
    conversation_files.save_browser_tabs("conversation-1", {"1": {"tab_id": 1, "agent_id": "root-1"}})
    conversation_files.save_terminal("conversation-1", {"root-1": [{"cmd_id": "command-1"}]})
    conversation_files.save_preview_state("conversation-1", {"active_tab": "browser"})
    conversation_files.save_conversation_profile("conversation-1", "general")
    body = await (await client.post(f"{SESSIONS}/conversation-1/resume")).json()
    assert "messages" not in body
    assert [event["id"] for event in body["events"]] == ["evt_conversation-1"]
    assert body["browser_tabs"] == [{"tab_id": 1, "agent_id": "root-1"}]
    assert body["terminal"] == {"root-1": [{"cmd_id": "command-1"}]}
    assert body["preview_state"] == {"active_tab": "browser"}
    assert body["profile_id"] == "general"
    assert body["active_run"] is None


async def test_resume_route_returns_404_for_unknown_conversation(client, conversation_files) -> None:
    assert (await client.post(f"{SESSIONS}/missing/resume")).status == 404
    assert not (conversation_files.root / "missing").exists()


async def test_resume_route_returns_active_run_at_persisted_cursor(client, model) -> None:
    """The cursor identifies the newest snapshot event from the active run."""
    model.release("conversation-1")
    await remaining_records(await send_chat(client, "conversation-1", "first"))
    model.hold("conversation-1")
    run = await _hold_run(client, model, "conversation-1")
    started, user = await next_record(run), await next_record(run)
    assert user["payload"]["type"] == "user_message"
    queued = await client.post("/api/chat", json={
        "message": "also this", "conversation_id": "conversation-1", "profile_id": "test",
    })
    assert queued.status == 202
    body = await (await client.post(f"{SESSIONS}/conversation-1/resume")).json()
    assert body["active_run"] == {
        "run_id": started["run_id"], "status": "running", "last_seq": user["seq"] + 1, "resume_after_seq": user["seq"],
    }


async def test_resume_route_returns_active_run_before_first_persisted_event(client, model, conversation_files) -> None:
    """An active run with nothing on disk yet is discoverable with a cursor of zero."""
    run = await _hold_run(client, model, "conversation-new")
    started = await next_record(run)
    (conversation_files.root / "conversation-new" / "events.jsonl").unlink()
    response = await client.post(f"{SESSIONS}/conversation-new/resume")
    assert response.status == 200
    active = (await response.json())["active_run"]
    assert active["run_id"] == started["run_id"]
    assert active["resume_after_seq"] == 0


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


async def test_archive_moves_conversation_and_releases_live_resources(client, model, conversation_files) -> None:
    model.release("c1")
    await remaining_records(await send_chat(client, "c1", "Plan the reunion"))
    assert (await client.post(f"{SESSIONS}/c1/archive")).status == 204
    assert conversation_files.conversation_exists("c1") is False
    assert [s.conversation_id for s in conversation_files.list_archived_conversations()] == ["c1"]
    await remaining_records(await send_chat(client, "c1", "hello"))
    assert "Plan the reunion" not in json.dumps(model.requests[-1])


async def test_archive_missing_404(client) -> None:
    assert (await client.post(f"{SESSIONS}/ghost/archive")).status == 404


@pytest.mark.parametrize("method,path,verb", [
    ("post", "/c1/archive", "archiving"), ("delete", "/c1", "deleting"),
])
async def test_archive_or_delete_while_running_409(client, model, method, path, verb, conversation_files) -> None:
    """Storage cannot move while its run is still writing."""
    await _hold_run(client, model, "c1")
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


async def test_delete_releases_live_conversation_resources(client, model, conversation_files) -> None:
    model.release("c1")
    await remaining_records(await send_chat(client, "c1", "Plan the reunion"))
    assert (await client.delete(f"{SESSIONS}/c1")).status == 204
    assert conversation_files.conversation_exists("c1") is False
    await remaining_records(await send_chat(client, "c1", "hello"))
    assert "Plan the reunion" not in json.dumps(model.requests[-1])


@pytest.mark.parametrize("method,path", [("delete", "/c1"), ("post", "/c1/archive")])
async def test_delete_and_archive_with_a_goal_run_return_409_with_the_goal_sentence(
    start_app, model, method, path, conversation_files,
) -> None:
    _seed(conversation_files, "c1")
    GoalStore(conversation_files.root).create("c1", "Plan the reunion")
    client = await start_app()
    await _hold_run(client, model, "c1")
    resp = await getattr(client, method)(SESSIONS + path)
    assert resp.status == 409
    assert await resp.json() == {"error": "This chat's goal is working. Pause the goal first, then try again."}
    assert conversation_files.conversation_exists("c1") is True


async def test_delete_of_a_goal_chat_leaves_no_goal_file_and_clears_memory(
    start_app, settings, conversation_files,
) -> None:
    _seed(conversation_files, "c1")
    GoalStore(conversation_files.root).create("c1", "Plan the reunion")
    settings.save({"goals_enabled": True})
    client = await start_app()
    assert (await _goal(client, "c1")) is not None
    assert (await client.delete(f"{SESSIONS}/c1")).status == 204
    assert (await _goal(client, "c1")) is None
    stream = await ActivityStream.open(client)
    await stream.next(skip=("conversation_resync",))
    assert await stream.next(skip=("conversation_resync",)) == {"type": "goal_snapshot", "goals": []}
    assert not (conversation_files.root / "c1").exists()
    assert GoalStore(conversation_files.root).latest_goals() == []


async def test_archive_then_restore_leaves_the_goal_paused_and_open(start_app, settings, conversation_files) -> None:
    _seed(conversation_files, "c1")
    goal = GoalStore(conversation_files.root).create("c1", "Plan the reunion")
    settings.save({"goals_enabled": True})
    client = await start_app()
    assert (await client.post(f"{SESSIONS}/c1/archive")).status == 204
    assert (await _goal(client, "c1")) is None
    assert (await client.post(f"{SESSIONS}/c1/unarchive")).status == 204
    restored = await _goal(client, "c1")
    assert restored is not None and restored["id"] == goal.id and restored["paused"] is True
    assert restored["next"]["kind"] == "wake"


async def test_archived_chat_error_says_restore_first(client, settings, conversation_files) -> None:
    _seed(conversation_files, "c1")
    settings.save({"goals_enabled": True})
    assert (await client.post(f"{SESSIONS}/c1/archive")).status == 204
    resp = await client.post(f"{SESSIONS}/c1/goal", json={"objective": "Plan", "profile_id": "test"})
    assert resp.status == 400
    assert await resp.json() == {"error": "This conversation is archived. Restore it first."}


# ── Title generation ────────────────────────────────────────────────


async def _generate(client, body):
    return await client.post(f"{SESSIONS}/c1/title", json=body)


async def test_title_is_generated_saved_and_returned(client, title, conversation_files) -> None:
    resp = await _generate(client, {"first_message": "how do I flush the muxer"})
    assert resp.status == 200
    assert (await resp.json())["title"] == "A Snappy Title"
    assert conversation_files.load_conversation_metadata("c1")["title"] == "A Snappy Title"
    assert len(title.requests) == 1
    assert "how do I flush the muxer" in title.requests[0][-1]["content"]


async def test_existing_title_is_returned_not_regenerated(client, title, conversation_files) -> None:
    conversation_files.save_conversation_title("c1", "User Named This")
    resp = await _generate(client, {"first_message": "hello"})
    assert resp.status == 200
    assert (await resp.json())["title"] == "User Named This"
    assert conversation_files.load_conversation_metadata("c1")["title"] == "User Named This"
    assert title.requests == []


@pytest.mark.parametrize("body", [{"first_message": "   "}, {}, ["nope"]])
async def test_title_needs_a_first_message_400(client, title, body) -> None:
    assert (await _generate(client, body)).status == 400
    assert title.requests == []


async def test_title_model_failure_falls_back_to_the_first_message(client, title, conversation_files) -> None:
    title.error = RuntimeError("model unavailable")
    resp = await _generate(client, {"first_message": "  how do I\n flush the muxer  "})
    assert resp.status == 200
    assert (await resp.json())["title"] == "how do I flush the muxer"
    assert conversation_files.load_conversation_metadata("c1")["title"] == "how do I flush the muxer"
