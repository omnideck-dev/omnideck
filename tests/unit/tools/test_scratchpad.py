"""Unit tests for the disk-backed scratchpad tools."""

import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from events import bind_scope
from settings import load_config
from tools import recall_from_scratchpad, save_to_scratchpad


@pytest.fixture(autouse=True)
def _home_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The scratchpad tools find their folder through the configured home folder."""
    monkeypatch.setenv("OMNIDECK_HOME_DIR", str(tmp_path))
    load_config.cache_clear()
    yield
    load_config.cache_clear()


@contextmanager
def _conversation(conversation_id: str = "test-conv"):
    with bind_scope(MagicMock(), conversation_id=conversation_id, frames=(("root", "agent"),)):
        yield


@pytest.mark.unit
async def test_save_and_recall():
    """Save a key, recall it, and verify the value matches."""
    with _conversation():
        save_result = await save_to_scratchpad("color", "blue")
        recall_result = await recall_from_scratchpad("color")
    assert save_result == {"status": "ok", "key": "color", "value": "blue"}
    assert recall_result == {"status": "ok", "key": "color", "value": "blue"}


@pytest.mark.unit
async def test_recall_missing_key():
    """Recalling a key that was never saved returns not_found."""
    with _conversation():
        result = await recall_from_scratchpad("nonexistent")
    assert result == {"status": "not_found", "key": "nonexistent"}


@pytest.mark.unit
async def test_recall_all():
    """Save multiple keys, recall with key=None to get all items."""
    with _conversation():
        await save_to_scratchpad("a", "1")
        await save_to_scratchpad("b", "2")
        await save_to_scratchpad("c", "3")
        result = await recall_from_scratchpad(key=None)
    assert result == {"status": "ok", "items": {"a": "1", "b": "2", "c": "3"}}


@pytest.mark.unit
async def test_recall_all_empty():
    """Recalling all from an empty scratchpad returns an empty dict."""
    with _conversation():
        result = await recall_from_scratchpad(key=None)
    assert result == {"status": "ok", "items": {}}


@pytest.mark.unit
async def test_overwrite():
    """Saving the same key twice overwrites the previous value."""
    with _conversation():
        await save_to_scratchpad("x", "old")
        await save_to_scratchpad("x", "new")
        result = await recall_from_scratchpad("x")
    assert result == {"status": "ok", "key": "x", "value": "new"}


@pytest.mark.unit
async def test_persists_to_disk(tmp_path: Path):
    """Scratchpad writes flush to a JSON file under the conversation folder."""
    with _conversation("disk-conv"):
        await save_to_scratchpad("k", "v")
    disk_path = tmp_path / "conversations" / "disk-conv" / "scratchpad.json"
    assert json.loads(disk_path.read_text())["k"] == "v"


@pytest.mark.unit
async def test_conversations_do_not_share_notes():
    """A note saved in one conversation is not visible in another."""
    with _conversation("one"):
        await save_to_scratchpad("k", "v")
    with _conversation("two"):
        result = await recall_from_scratchpad("k")
    assert result == {"status": "not_found", "key": "k"}
