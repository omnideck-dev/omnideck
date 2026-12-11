"""Tests for migration 007: legacy conversation files become events.jsonl."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.unit.migrations.support import run_migration

_SUMMARY_PREFIX = "[Conversation summary — earlier messages were compacted]\n\n"
ROOT_AGENT = "root.computron.1"


def _conversation(state: Path, history: list[dict], events: list[dict] | None = None) -> Path:
    conv = state / "conversations" / "c1"
    conv.mkdir(parents=True)
    (conv / "history.json").write_text(json.dumps(history), encoding="utf-8")
    if events is not None:
        (conv / "events.json").write_text(json.dumps(events), encoding="utf-8")
    return conv


def _started(agent_id: str = ROOT_AGENT, parent: str | None = None, ts: str = "2026-01-01T00:00:00+00:00") -> dict:
    return {
        "type": "agent_started", "agent_id": agent_id, "agent_name": "COMPUTRON",
        "parent_agent_id": parent, "timestamp": ts,
    }


def _rows(conv: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in (conv / "events.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def migrate(state: Path) -> None:
    run_migration("007_events_first", state)


@pytest.mark.unit
def test_every_event_has_depth_and_a_timezone(tmp_path):
    conv = _conversation(
        tmp_path,
        [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
        [_started(ts="2026-06-01T16:28:03.477604")],
    )

    migrate(tmp_path)

    rows = _rows(conv)
    assert rows
    assert all(row["depth"] == 0 for row in rows)
    assert all(row["timestamp"].endswith("+00:00") for row in rows)


@pytest.mark.unit
def test_legacy_files_move_to_backups(tmp_path):
    conv = _conversation(tmp_path, [{"role": "user", "content": "hi"}], [_started()])

    migrate(tmp_path)

    assert not (conv / "history.json").exists()
    assert not (conv / "events.json").exists()
    backup = tmp_path / ".backups" / "007_events_first" / "conversations" / "c1"
    assert (backup / "history.json").exists()
    assert (backup / "events.json").exists()


@pytest.mark.unit
def test_synthesized_compaction_embeds_stats_with_scope(tmp_path):
    """Migrated compaction events carry the stats block the UI chip reads."""
    compacted = [
        {"role": "user", "content": "t1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "t2"},
        {"role": "assistant", "content": "a2"},
    ]
    conv = _conversation(
        tmp_path,
        [
            {"role": "user", "content": _SUMMARY_PREFIX + "summary"},
            {"role": "user", "content": "t3"},
            {"role": "assistant", "content": "a3"},
        ],
        [_started()],
    )
    summaries = conv / "summaries"
    summaries.mkdir()
    (summaries / "rec1.json").write_text(json.dumps({
        "id": "rec1",
        "summary_text": "summary",
        "created_at": "2026-01-01T00:00:10+00:00",
        "model": "test-model",
        "input_char_count": 100,
        "elapsed_seconds": 0.5,
        "input_messages": compacted,
    }), encoding="utf-8")

    migrate(tmp_path)

    (comp,) = [row for row in _rows(conv) if row["type"] == "compaction"]
    stats = comp["stats"]
    assert stats["scope"]["user_messages"] == 2
    assert stats["summary_chars"] == len("summary")
    assert stats["summary_tokens"] == len("summary") // 4
    assert stats["summary_lines"] == 1


@pytest.mark.unit
def test_migrate_conversation_routes_screenshots_to_sidecar(tmp_path):
    """Old browser screenshots never land in events.jsonl.

    The final snapshot per tab goes to browser_tabs.json.
    """
    conv = _conversation(
        tmp_path,
        [{"role": "user", "content": "open a page"}, {"role": "assistant", "content": "done"}],
        [
            _started(),
            {"type": "browser_screenshot", "agent_id": ROOT_AGENT,
             "url": "https://a.example", "title": "A", "screenshot": "old==",
             "tab_id": "t1", "timestamp": "2026-01-01T00:00:01+00:00"},
            {"type": "browser_screenshot", "agent_id": ROOT_AGENT,
             "url": "https://b.example", "title": "B", "screenshot": "new==",
             "tab_id": "t1", "timestamp": "2026-01-01T00:00:02+00:00"},
        ],
    )

    migrate(tmp_path)

    assert "browser_screenshot" not in [row["type"] for row in _rows(conv)]
    tabs = json.loads((conv / "browser_tabs.json").read_text(encoding="utf-8"))
    assert set(tabs) == {"t1"}
    assert tabs["t1"]["screenshot"] == "new=="
    assert tabs["t1"]["url"] == "https://b.example"


@pytest.mark.unit
def test_migrate_conversation_routes_terminal_to_sidecar(tmp_path):
    """Old terminal output never lands in events.jsonl.

    The merged transcript goes to terminal.json.
    """
    conv = _conversation(
        tmp_path,
        [{"role": "user", "content": "run the build"}, {"role": "assistant", "content": "done"}],
        [
            _started(),
            {"type": "terminal_output", "agent_id": ROOT_AGENT,
             "cmd_id": "c-1", "cmd": "make", "status": "running",
             "timestamp": "2026-01-01T00:00:01+00:00"},
            {"type": "terminal_output", "agent_id": ROOT_AGENT,
             "cmd_id": "c-1", "cmd": "make", "status": "streaming",
             "stdout": "cc -o app\n", "timestamp": "2026-01-01T00:00:02+00:00"},
            {"type": "terminal_output", "agent_id": ROOT_AGENT,
             "cmd_id": "c-1", "cmd": "make", "status": "completed",
             "stdout": "cc -o app\nok\n", "exit_code": 0,
             "timestamp": "2026-01-01T00:00:03+00:00"},
        ],
    )

    migrate(tmp_path)

    assert "terminal_output" not in [row["type"] for row in _rows(conv)]
    transcripts = json.loads((conv / "terminal.json").read_text(encoding="utf-8"))
    (entry,) = transcripts["root.computron.1"]
    assert entry["status"] == "completed"
    assert entry["stdout"] == "cc -o app\nok\n"
