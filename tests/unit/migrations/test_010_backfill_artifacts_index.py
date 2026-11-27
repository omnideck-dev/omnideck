"""Tests for migration 010: backfill the artifacts index from event logs."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from artifacts import ArtifactStore
from settings import load_config
from tests.unit.migrations.support import run_migration

pytestmark = pytest.mark.unit


@pytest.fixture()
def env(tmp_path: Path, monkeypatch) -> SimpleNamespace:
    vc_home = tmp_path / "vc"
    vc_home.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setattr(load_config().virtual_computer, "home_dir", str(vc_home))
    store = ArtifactStore(state_dir / "artifacts", vc_home)
    return SimpleNamespace(state_dir=state_dir, vc_home=vc_home, store=store)


def migrate(state_dir: Path) -> None:
    run_migration("010_backfill_artifacts_index", state_dir)


def _make_file(vc_home: Path, name: str) -> str:
    p = vc_home / name
    p.write_text("data", encoding="utf-8")
    return str(p)


def _file_event(path: str, *, ts: str, filename: str | None = None, agent: str = "Claude") -> dict:
    return {
        "id": "evt_x", "type": "file_output", "timestamp": ts,
        "conversation_id": "ignored", "agent_id": "root.x.0", "agent_name": agent,
        "depth": 0, "filename": filename or Path(path).name,
        "content_type": "text/markdown", "path": path,
    }


def _write_events(state_dir: Path, conv_id: str, events: list[dict]) -> None:
    d = state_dir / "conversations" / conv_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "events.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8",
    )


def test_indexes_existing_files(env) -> None:
    a = _make_file(env.vc_home, "a.md")
    b = _make_file(env.vc_home, "b.md")
    _write_events(env.state_dir, "c1", [
        _file_event(a, ts="2026-01-01T00:00:00"),
        _file_event(b, ts="2026-01-01T01:00:00"),
    ])
    migrate(env.state_dir)
    assert {e.filename for e in env.store.list()} == {"a.md", "b.md"}
    assert {e.conversation_id for e in env.store.list()} == {"c1"}


def test_skips_missing_files(env) -> None:
    here = _make_file(env.vc_home, "here.md")
    gone = str(env.vc_home / "gone.md")
    _write_events(env.state_dir, "c1", [
        _file_event(here, ts="2026-01-01T00:00:00"),
        _file_event(gone, ts="2026-01-01T01:00:00"),
    ])
    migrate(env.state_dir)
    assert [e.filename for e in env.store.list()] == ["here.md"]


def test_ignores_non_file_output_events(env) -> None:
    a = _make_file(env.vc_home, "a.md")
    _write_events(env.state_dir, "c1", [
        {"id": "e1", "type": "agent_started", "timestamp": "2026-01-01T00:00:00",
         "conversation_id": "c1", "agent_id": "root.x.0", "agent_name": "Claude"},
        _file_event(a, ts="2026-01-01T01:00:00"),
    ])
    migrate(env.state_dir)
    assert [e.filename for e in env.store.list()] == ["a.md"]


def test_skips_file_output_without_path(env) -> None:
    event = _file_event("ignored", ts="2026-01-01T00:00:00")
    del event["path"]
    _write_events(env.state_dir, "c1", [event])
    migrate(env.state_dir)
    assert env.store.list() == []


def test_dedupes_repeated_path_created_and_updated(env) -> None:
    a = _make_file(env.vc_home, "a.md")
    _write_events(env.state_dir, "c1", [
        _file_event(a, ts="2026-01-01T00:00:00"),
        _file_event(a, ts="2026-02-01T00:00:00"),
    ])
    migrate(env.state_dir)
    entries = env.store.list()
    assert len(entries) == 1
    assert entries[0].created_at == "2026-01-01T00:00:00"
    assert entries[0].updated_at == "2026-02-01T00:00:00"


def test_multiple_conversations(env) -> None:
    a = _make_file(env.vc_home, "a.md")
    b = _make_file(env.vc_home, "b.md")
    _write_events(env.state_dir, "c1", [_file_event(a, ts="2026-01-01T00:00:00")])
    _write_events(env.state_dir, "c2", [_file_event(b, ts="2026-01-01T00:00:00")])
    migrate(env.state_dir)
    assert {(e.conversation_id, e.filename) for e in env.store.list()} == {
        ("c1", "a.md"), ("c2", "b.md"),
    }


def test_idempotent_on_rerun(env) -> None:
    a = _make_file(env.vc_home, "a.md")
    _write_events(env.state_dir, "c1", [
        _file_event(a, ts="2026-01-01T00:00:00"),
        _file_event(a, ts="2026-02-01T00:00:00"),
    ])
    migrate(env.state_dir)
    migrate(env.state_dir)
    entries = env.store.list()
    assert len(entries) == 1
    assert entries[0].created_at == "2026-01-01T00:00:00"
    assert entries[0].updated_at == "2026-02-01T00:00:00"


def test_no_conversations_dir_is_noop(env) -> None:
    migrate(env.state_dir)
    assert env.store.list() == []
    assert not (env.state_dir / "artifacts").exists()


def test_index_written_under_state_dir_only(env, tmp_path: Path) -> None:
    a = _make_file(env.vc_home, "a.md")
    _write_events(env.state_dir, "c1", [_file_event(a, ts="2026-01-01T00:00:00")])
    migrate(env.state_dir)
    assert (env.state_dir / "artifacts" / "index.json").is_file()
    assert not (tmp_path / "artifacts").exists()
