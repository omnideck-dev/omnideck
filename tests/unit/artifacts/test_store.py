"""Unit tests for the artifacts index store."""

from __future__ import annotations

import json
from pathlib import Path

from artifacts import ArtifactStore


def test_record_creates_entry(store: ArtifactStore, record_file) -> None:
    record_file("c1", "report.md", timestamp="2026-01-01T00:00:00")
    entries = store.list()
    assert len(entries) == 1
    e = entries[0]
    assert e.conversation_id == "c1"
    assert e.filename == "report.md"
    assert e.content_type == "text/markdown"
    assert e.agent_name == "Claude"
    assert e.created_at == e.updated_at == "2026-01-01T00:00:00"


def test_index_saved_in_index_dir(store: ArtifactStore, record_file, tmp_path: Path) -> None:
    entry = record_file("c1", "report.md", timestamp="2026-01-01T00:00:00")
    stored = json.loads((tmp_path / "index" / "index.json").read_text())
    assert list(stored["artifacts"]) == [entry.id]


def test_record_dedupes_by_conversation_and_path(store: ArtifactStore, record_file) -> None:
    first = record_file("c1", "report.md", timestamp="2026-01-01T00:00:00")
    second = record_file("c1", "report.md", timestamp="2026-01-02T00:00:00")
    assert first.id == second.id
    entries = store.list()
    assert len(entries) == 1
    assert entries[0].created_at == "2026-01-01T00:00:00"
    assert entries[0].updated_at == "2026-01-02T00:00:00"


def test_same_path_different_conversations_are_distinct(store: ArtifactStore, make_file) -> None:
    path = make_file("shared.md")
    ids = {
        store.record(
            conversation_id=conv, path=path, filename="shared.md",
            content_type="text/markdown", agent_name=None, sent_at="2026-01-01T00:00:00",
        ).id
        for conv in ("c1", "c2")
    }
    assert len(ids) == 2
    assert store.count() == 2


def test_get_returns_entry_by_id(store: ArtifactStore, record_file) -> None:
    entry = record_file("c1", "report.md", timestamp="2026-01-01T00:00:00")
    assert store.get(entry.id) == entry
    assert store.get("nope") is None


def test_count_on_empty_store(store: ArtifactStore) -> None:
    assert store.count() == 0
    assert store.list() == []


def test_unreadable_index_starts_empty(store: ArtifactStore, tmp_path: Path) -> None:
    (tmp_path / "index").mkdir()
    (tmp_path / "index" / "index.json").write_text("{not json")
    assert store.list() == []


def test_list_filters_by_conversation(store: ArtifactStore, record_file) -> None:
    record_file("c1", "a.md", timestamp="2026-01-01T00:00:00")
    record_file("c2", "b.md", timestamp="2026-01-01T00:00:00")
    assert [e.conversation_id for e in store.list("c1")] == ["c1"]
    assert len(store.list()) == 2


def test_list_is_newest_first(store: ArtifactStore, record_file) -> None:
    record_file("c1", "old.md", timestamp="2026-01-01T00:00:00")
    record_file("c1", "new.md", timestamp="2026-02-01T00:00:00")
    assert [e.filename for e in store.list()] == ["new.md", "old.md"]


def test_reconcile_marks_present_and_missing_without_mutating(store: ArtifactStore, record_file) -> None:
    record_file("c1", "here.md", timestamp="2026-01-01T00:00:00")
    gone = record_file("c1", "gone.md", timestamp="2026-01-01T00:00:00")
    Path(gone.path).unlink()

    viewed = {v.filename: v.status for v in store.reconcile(store.list())}
    assert viewed == {"here.md": "present", "gone.md": "missing"}
    assert store.count() == 2


def test_reconcile_marks_path_escaping_home_as_missing(store: ArtifactStore) -> None:
    store.record(
        conversation_id="c1", path="/etc/passwd", filename="passwd",
        content_type="text/plain", agent_name=None, sent_at="2026-01-01T00:00:00",
    )
    assert store.reconcile(store.list())[0].status == "missing"


def test_reconcile_resolves_relative_paths_under_files_root(store: ArtifactStore, make_file) -> None:
    make_file("docs/rel.md")
    store.record(
        conversation_id="c1", path="docs/rel.md", filename="rel.md",
        content_type="text/markdown", agent_name=None, sent_at="2026-01-01T00:00:00",
    )
    assert store.reconcile(store.list())[0].status == "present"


def test_delete_entry_only_keeps_file(store: ArtifactStore, record_file) -> None:
    entry = record_file("c1", "keep.md", timestamp="2026-01-01T00:00:00")
    assert store.delete(entry.id) is True
    assert store.list() == []
    assert Path(entry.path).is_file()


def test_delete_with_file_unlinks(store: ArtifactStore, record_file) -> None:
    entry = record_file("c1", "remove.md", timestamp="2026-01-01T00:00:00")
    assert store.delete(entry.id, delete_file=True) is True
    assert store.list() == []
    assert not Path(entry.path).exists()


def test_delete_with_file_never_reaches_outside_files_root(store: ArtifactStore, tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("keep")
    entry = store.record(
        conversation_id="c1", path=str(outside), filename="outside.md",
        content_type="text/markdown", agent_name=None, sent_at="2026-01-01T00:00:00",
    )
    assert store.delete(entry.id, delete_file=True) is True
    assert outside.is_file()


def test_delete_unknown_id_returns_false(store: ArtifactStore) -> None:
    assert store.delete("nope") is False


def test_prune_missing_removes_only_missing(store: ArtifactStore, record_file) -> None:
    record_file("c1", "here.md", timestamp="2026-01-01T00:00:00")
    gone = record_file("c1", "gone.md", timestamp="2026-01-01T00:00:00")
    Path(gone.path).unlink()

    assert store.prune_missing() == 1
    assert [e.filename for e in store.list()] == ["here.md"]


def test_prune_missing_scoped_by_conversation(store: ArtifactStore, record_file) -> None:
    g1 = record_file("c1", "g1.md", timestamp="2026-01-01T00:00:00")
    g2 = record_file("c2", "g2.md", timestamp="2026-01-01T00:00:00")
    Path(g1.path).unlink()
    Path(g2.path).unlink()

    assert store.prune_missing("c1") == 1
    assert {e.conversation_id for e in store.list()} == {"c2"}


def test_prune_missing_keeps_present(store: ArtifactStore, record_file) -> None:
    record_file("c1", "here.md", timestamp="2026-01-01T00:00:00")
    assert store.prune_missing() == 0
    assert store.count() == 1
