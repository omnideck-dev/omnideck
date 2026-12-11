"""Unit tests for the disk-backed scratchpad tools."""

import json
from pathlib import Path

import pytest

from tools import Scratchpad


def _pad(tmp_path: Path, conversation_id: str | None = "test-conv") -> Scratchpad:
    return Scratchpad(tmp_path / "conversations", conversation_id=lambda: conversation_id)


@pytest.mark.unit
async def test_save_and_recall(tmp_path):
    """Save a key, recall it, and verify the value matches."""
    pad = _pad(tmp_path)
    save_result = await pad.save_to_scratchpad("color", "blue")
    recall_result = await pad.recall_from_scratchpad("color")
    assert save_result == {"status": "ok", "key": "color", "value": "blue"}
    assert recall_result == {"status": "ok", "key": "color", "value": "blue"}


@pytest.mark.unit
async def test_recall_missing_key(tmp_path):
    """Recalling a key that was never saved returns not_found."""
    result = await _pad(tmp_path).recall_from_scratchpad("nonexistent")
    assert result == {"status": "not_found", "key": "nonexistent"}


@pytest.mark.unit
async def test_recall_all(tmp_path):
    """Save multiple keys, recall with key=None to get all items."""
    pad = _pad(tmp_path)
    await pad.save_to_scratchpad("a", "1")
    await pad.save_to_scratchpad("b", "2")
    await pad.save_to_scratchpad("c", "3")
    result = await pad.recall_from_scratchpad(key=None)
    assert result == {"status": "ok", "items": {"a": "1", "b": "2", "c": "3"}}


@pytest.mark.unit
async def test_recall_all_empty(tmp_path):
    """Recalling all from an empty scratchpad returns an empty dict."""
    result = await _pad(tmp_path).recall_from_scratchpad(key=None)
    assert result == {"status": "ok", "items": {}}


@pytest.mark.unit
async def test_overwrite(tmp_path):
    """Saving the same key twice overwrites the previous value."""
    pad = _pad(tmp_path)
    await pad.save_to_scratchpad("x", "old")
    await pad.save_to_scratchpad("x", "new")
    result = await pad.recall_from_scratchpad("x")
    assert result == {"status": "ok", "key": "x", "value": "new"}


@pytest.mark.unit
async def test_persists_to_disk(tmp_path: Path):
    """Scratchpad writes flush to a JSON file under the conversation folder."""
    await _pad(tmp_path, "disk-conv").save_to_scratchpad("k", "v")
    disk_path = tmp_path / "conversations" / "disk-conv" / "scratchpad.json"
    assert json.loads(disk_path.read_text())["k"] == "v"


@pytest.mark.unit
async def test_conversations_do_not_share_notes(tmp_path):
    """A note saved in one conversation is not visible in another."""
    await _pad(tmp_path, "one").save_to_scratchpad("k", "v")
    result = await _pad(tmp_path, "two").recall_from_scratchpad("k")
    assert result == {"status": "not_found", "key": "k"}


@pytest.mark.unit
async def test_writes_from_another_agent_are_kept(tmp_path):
    """A save merges with notes another agent in the same conversation wrote."""
    await _pad(tmp_path).save_to_scratchpad("a", "1")
    await _pad(tmp_path).save_to_scratchpad("b", "2")
    result = await _pad(tmp_path).recall_from_scratchpad(key=None)
    assert result == {"status": "ok", "items": {"a": "1", "b": "2"}}
