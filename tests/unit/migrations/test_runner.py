"""Tests for the migration runner.

Runner-level tests only. The plan is replaced with recording lambdas so the
assertions don't go stale every time a new migration lands.
"""

import json

import pytest

from migrations import run_migrations


def _load_applied(state_dir):
    return set(json.loads((state_dir / ".migrations.json").read_text()))


def _save_applied(state_dir, applied):
    (state_dir / ".migrations.json").write_text(json.dumps(sorted(applied)))


@pytest.mark.unit
def test_no_state_dir_is_noop(tmp_path):
    """Runner does nothing if the state directory doesn't exist —
    not even loading the migration list."""
    calls: list[str] = []
    plan = lambda _vault: [("a", lambda _d: calls.append("a"))]
    run_migrations(tmp_path / "nonexistent", tmp_path / "vault", plan=plan)
    assert calls == []


@pytest.mark.unit
def test_runs_pending_migrations_in_declared_order(tmp_path):
    """All migrations run when the applied set is empty, and they
    run in the order declared in the plan — not alphabetically,
    not in parallel."""
    calls: list[str] = []
    plan = lambda _vault: [
        ("a", lambda _d: calls.append("a")),
        ("b", lambda _d: calls.append("b")),
        ("c", lambda _d: calls.append("c")),
    ]
    run_migrations(tmp_path, tmp_path / "vault", plan=plan)
    assert calls == ["a", "b", "c"]


@pytest.mark.unit
def test_skips_already_applied(tmp_path):
    """Migrations whose names are in the applied set are not invoked.
    Pending ones still run."""
    calls: list[str] = []
    plan = lambda _vault: [
        ("a", lambda _d: calls.append("a")),
        ("b", lambda _d: calls.append("b")),
        ("c", lambda _d: calls.append("c")),
    ]
    _save_applied(tmp_path, {"a", "b"})
    run_migrations(tmp_path, tmp_path / "vault", plan=plan)
    assert calls == ["c"]
    assert _load_applied(tmp_path) == {"a", "b", "c"}


@pytest.mark.unit
def test_running_twice_is_idempotent(tmp_path):
    """Two consecutive runs leave the applied set unchanged and don't
    re-invoke any migration on the second pass — the property a user
    relies on every time the app boots."""
    calls: list[str] = []
    plan = lambda _vault: [
        ("a", lambda _d: calls.append("a")),
        ("b", lambda _d: calls.append("b")),
    ]
    run_migrations(tmp_path, tmp_path / "vault", plan=plan)
    applied_first = _load_applied(tmp_path)
    run_migrations(tmp_path, tmp_path / "vault", plan=plan)
    applied_second = _load_applied(tmp_path)
    assert calls == ["a", "b"]
    assert applied_first == applied_second == {"a", "b"}


@pytest.mark.unit
def test_applied_file_persists_to_disk(tmp_path):
    """After a successful run, ``.migrations.json`` on disk reflects
    every migration that was invoked. The runner doesn't keep state
    in memory only — a crash mid-run still records prior successes."""
    plan = lambda _vault: [
        ("a", lambda _d: None),
        ("b", lambda _d: None),
    ]
    run_migrations(tmp_path, tmp_path / "vault", plan=plan)
    raw = json.loads((tmp_path / ".migrations.json").read_text())
    assert set(raw) == {"a", "b"}


@pytest.mark.unit
def test_partial_failure_records_prior_successes(tmp_path):
    """If a migration raises, the runner stops — but every migration
    that succeeded before the failure is still recorded as applied,
    so a fixed re-run picks up where it left off rather than re-running
    already-completed work."""
    def _bang(_d):
        msg = "boom"
        raise RuntimeError(msg)

    plan = lambda _vault: [
        ("a", lambda _d: None),
        ("b", _bang),
        ("c", lambda _d: None),
    ]
    with pytest.raises(RuntimeError, match="boom"):
        run_migrations(tmp_path, tmp_path / "vault", plan=plan)
    # 'a' completed, 'b' raised, 'c' never ran.
    assert _load_applied(tmp_path) == {"a"}
