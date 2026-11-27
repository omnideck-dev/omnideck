"""Unit tests for the conversation folder registry."""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from conversations import ConversationFiles

pytestmark = pytest.mark.unit


@pytest.fixture()
def files(tmp_path: Path) -> ConversationFiles:
    ids = (f"folder-{n}" for n in itertools.count(1))
    ticks = (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=n) for n in itertools.count())
    return ConversationFiles(tmp_path, clock=lambda: next(ticks), new_id=lambda: next(ids))


def test_create_returns_populated_folder(files: ConversationFiles) -> None:
    """A created folder has an id, the given name, the default icon, and a timestamp."""
    folder = files.create_folder("Work")
    assert folder.id == "folder-1"
    assert folder.name == "Work"
    assert folder.icon == "bi-folder"
    assert folder.created_at == "2026-01-01T00:00:00+00:00"


def test_create_with_icon(files: ConversationFiles) -> None:
    """A supplied icon is stored on the folder."""
    assert files.create_folder("Work", icon="bi-briefcase").icon == "bi-briefcase"


def test_folders_saved_beside_conversations(files: ConversationFiles) -> None:
    """The registry is one JSON file in the conversations root."""
    files.create_folder("Work")
    stored = json.loads((files.root / "_folders.json").read_text())
    assert [f["id"] for f in stored] == ["folder-1"]


def test_list_returns_created_folders(files: ConversationFiles) -> None:
    """Created folders come back from the listing in creation order."""
    files.create_folder("Work")
    files.create_folder("Side projects")
    assert [f.name for f in files.list_folders()] == ["Work", "Side projects"]


def test_order_increases_per_folder(files: ConversationFiles) -> None:
    """Each new folder sorts after the previous one."""
    a = files.create_folder("A")
    b = files.create_folder("B")
    assert b.order > a.order


def test_list_sorts_by_order(files: ConversationFiles) -> None:
    """A folder moved to a lower order is listed first."""
    files.create_folder("A")
    b = files.create_folder("B")
    files.update_folder(b.id, order=0)
    assert [f.name for f in files.list_folders()] == ["B", "A"]


def test_name_is_trimmed_and_capped(files: ConversationFiles) -> None:
    """Folder names are stripped and capped at the length limit."""
    assert files.create_folder("   " + "x" * 80 + "   ").name == "x" * 40


def test_update_renames(files: ConversationFiles) -> None:
    """Updating the name persists the new name."""
    folder = files.create_folder("Draft")
    updated = files.update_folder(folder.id, name="Final")
    assert updated is not None
    assert updated.name == "Final"
    assert files.list_folders()[0].name == "Final"


def test_update_reicons(files: ConversationFiles) -> None:
    """Updating the icon persists it."""
    folder = files.create_folder("Work")
    files.update_folder(folder.id, icon="bi-star")
    assert files.list_folders()[0].icon == "bi-star"


def test_update_missing_returns_none(files: ConversationFiles) -> None:
    """Updating an unknown folder returns None."""
    assert files.update_folder("nope", name="x") is None


def test_delete_removes_folder(files: ConversationFiles) -> None:
    """Deleting a folder drops it from the registry."""
    folder = files.create_folder("Trash me")
    assert files.delete_folder(folder.id) is True
    assert files.list_folders() == []


def test_delete_missing_returns_false(files: ConversationFiles) -> None:
    """Deleting an unknown folder returns False."""
    assert files.delete_folder("nope") is False


def test_folder_exists(files: ConversationFiles) -> None:
    """folder_exists reflects registry membership."""
    folder = files.create_folder("Work")
    assert files.folder_exists(folder.id) is True
    assert files.folder_exists("nope") is False


def test_empty_registry_lists_nothing(files: ConversationFiles) -> None:
    """With no registry file, listing returns an empty list."""
    assert files.list_folders() == []


def test_corrupt_registry_lists_nothing(files: ConversationFiles) -> None:
    """An unreadable registry file is treated as empty."""
    files.root.mkdir(parents=True, exist_ok=True)
    (files.root / "_folders.json").write_text("{not json")
    assert files.list_folders() == []
