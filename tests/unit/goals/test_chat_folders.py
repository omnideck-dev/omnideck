"""Goals saved inside their chat's folder, and chat delete, archive and restore."""

import logging
import shutil
from pathlib import Path

import pytest

from goals import GoalNotFoundError, GoalStore

from tests.unit.goals.support import claim_wake, create, due_goals


@pytest.fixture
def store(tmp_path):
    return GoalStore(tmp_path)


def archive(root: Path, conversation_id: str) -> bool:
    destination = root / "_archived" / conversation_id
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(root / conversation_id, destination)
    return True


def unarchive(root: Path, conversation_id: str) -> bool:
    shutil.move(root / "_archived" / conversation_id, root / conversation_id)
    return True


def break_goal_file(root: Path, conversation_id: str, goal_id: str) -> Path:
    path = root / conversation_id / "goals" / goal_id / "goal.json"
    path.write_text(path.read_text()[:40])
    return path


def test_goal_is_saved_in_its_chat_folder(store, tmp_path):
    goal = create(store)
    folder = tmp_path / "chat" / "goals" / goal.id
    assert (folder / "goal.json").is_file()
    assert [path.name for path in (folder / "history").iterdir()] == ["000000000001.json"]


def test_chat_goals_read_opens_only_that_chat_folder(store, monkeypatch, tmp_path):
    goal = create(store)
    create(store, "other")
    reads: list[Path] = []
    original = Path.read_text

    def counted(path, *args, **kwargs):
        reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    assert [item.id for item in store.history("chat")] == [goal.id]
    assert all(path.parts[len(tmp_path.parts)] == "chat" for path in reads)


def test_list_reads_active_and_archived_chats(store, tmp_path):
    kept = create(store)
    archived = create(store, "old")
    store.archive_conversation("old", lambda: archive(tmp_path, "old"))
    assert {goal.id for goal in store.list()} == {kept.id, archived.id}


def test_archive_drops_chat_goals_from_memory(store, tmp_path):
    goal = create(store)
    store.archive_conversation("chat", lambda: archive(tmp_path, "chat"))
    assert store.get(goal.id) is None
    assert store.current("chat") is None
    assert due_goals(store) == []
    assert store.latest_goals() == []
    assert not (tmp_path / "chat").exists()
    assert due_goals(GoalStore(tmp_path)) == []


def test_unarchive_adds_chat_goals_back_paused(store, tmp_path):
    goal = create(store)
    store.archive_conversation("chat", lambda: archive(tmp_path, "chat"))
    store.unarchive_conversation("chat", lambda: unarchive(tmp_path, "chat"))
    restored = store.current("chat")
    assert restored is not None and restored.id == goal.id and restored.paused
    assert due_goals(store) == []
    assert [item.id for item in store.latest_goals()] == [goal.id]


def test_save_after_archive_raises_not_found_and_creates_no_folder(store, tmp_path):
    goal = create(store)
    store.archive_conversation("chat", lambda: archive(tmp_path, "chat"))
    with pytest.raises(GoalNotFoundError):
        store.update(goal.id, goal.revision + 1, summary="Late work")
    assert not (tmp_path / "chat").exists()


def test_save_after_delete_raises_not_found(store, tmp_path):
    goal = create(store)
    store.delete_conversation("chat", lambda: shutil.rmtree(tmp_path / "chat") is None)
    with pytest.raises(GoalNotFoundError):
        store.pause(goal.id)
    assert not (tmp_path / "chat").exists()


def test_archive_while_a_run_ends_leaves_one_copy(store, tmp_path):
    goal = claim_wake(store, create(store))
    store.archive_conversation("chat", lambda: archive(tmp_path, "chat"))
    assert store.finish_run(goal.id, "claim", "run-1", "success") is None
    assert not (tmp_path / "chat").exists()
    assert [path.parent.name for path in tmp_path.glob("*/*/goals/*/goal.json")] == [goal.id]


def test_list_skips_unreadable_goal_file(store, caplog, tmp_path):
    good = create(store)
    broken = create(store, "broken")
    path = break_goal_file(tmp_path, "broken", broken.id)
    with caplog.at_level(logging.ERROR):
        assert [goal.id for goal in store.list()] == [good.id]
    assert str(path) in caplog.text


def test_load_keeps_good_goals_when_one_file_is_broken(store, caplog, tmp_path):
    good = create(store)
    broken = create(store, "broken")
    path = break_goal_file(tmp_path, "broken", broken.id)
    fresh = GoalStore(tmp_path)
    with caplog.at_level(logging.ERROR):
        fresh.load()
    assert [goal.id for goal in due_goals(fresh)] == [good.id]
    assert fresh.current("chat").id == good.id
    assert str(path) in caplog.text


def test_chat_goals_read_skips_unreadable_goal_file(store, caplog, tmp_path):
    first = create(store)
    store.cancel(first.id)
    second = create(store)
    path = break_goal_file(tmp_path, "chat", second.id)
    with caplog.at_level(logging.ERROR):
        assert [goal.id for goal in store.history("chat")] == [first.id]
    assert store.latest("chat").id == first.id
    assert str(path) in caplog.text
