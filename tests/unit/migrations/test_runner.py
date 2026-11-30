"""Tests for the migration runner.

The ledger marks most migrations applied, so each test runs only a few real
steps that are safe on an empty state folder.
"""

import json

import pytest

from migrations import run_migrations
from tests.unit.migrations.support import MIGRATION_NAMES, mark_applied

PENDING = ("012_computron_path_rename", "013_goals_to_routines", "014_software_updates_setting")


def _load_applied(state_dir):
    return set(json.loads((state_dir / ".migrations.json").read_text()))


def _all_but(*names):
    return tuple(name for name in MIGRATION_NAMES if name not in names)


@pytest.mark.unit
def test_no_state_dir_is_noop(tmp_path, ran):
    """Runner does nothing if the state directory doesn't exist."""
    run_migrations(tmp_path / "nonexistent", tmp_path / "vault")
    assert ran == []
    assert not (tmp_path / "nonexistent").exists()


@pytest.mark.unit
def test_runs_pending_migrations_in_declared_order(tmp_path, ran):
    """Pending migrations run in the order the plan declares them."""
    mark_applied(tmp_path, _all_but(*PENDING))
    run_migrations(tmp_path, tmp_path / "vault")
    assert ran == list(PENDING)


@pytest.mark.unit
def test_skips_already_applied(tmp_path, ran):
    """Migrations whose names are in the applied set are not invoked.
    Pending ones still run."""
    mark_applied(tmp_path, _all_but("014_software_updates_setting"))
    run_migrations(tmp_path, tmp_path / "vault")
    assert ran == ["014_software_updates_setting"]
    assert _load_applied(tmp_path) == set(MIGRATION_NAMES)


@pytest.mark.unit
def test_running_twice_is_idempotent(tmp_path, ran):
    """Two consecutive runs leave the applied set unchanged and don't
    re-invoke any migration on the second pass."""
    mark_applied(tmp_path, _all_but(*PENDING))
    run_migrations(tmp_path, tmp_path / "vault")
    applied_first = _load_applied(tmp_path)
    run_migrations(tmp_path, tmp_path / "vault")
    applied_second = _load_applied(tmp_path)
    assert ran == list(PENDING)
    assert applied_first == applied_second == set(MIGRATION_NAMES)


@pytest.mark.unit
def test_applied_file_persists_to_disk(tmp_path):
    """After a successful run, ``.migrations.json`` on disk reflects
    every migration that was invoked."""
    mark_applied(tmp_path, _all_but(*PENDING))
    run_migrations(tmp_path, tmp_path / "vault")
    raw = json.loads((tmp_path / ".migrations.json").read_text())
    assert set(PENDING) <= set(raw)
    assert set(raw) == set(MIGRATION_NAMES)


@pytest.mark.unit
def test_partial_failure_records_prior_successes(tmp_path, ran):
    """If a migration raises, the runner stops, but every migration
    that succeeded before the failure is still recorded as applied."""
    vault = tmp_path / "vault"
    (vault / "creds").mkdir(parents=True)
    (vault / "creds" / "broken.meta").write_text("not json")
    failing = ("014_software_updates_setting", "broker:001_operation_grants", "016_connection_tool_categories")
    mark_applied(tmp_path, _all_but(*failing))
    with pytest.raises(ValueError, match="Cannot migrate connection metadata"):
        run_migrations(tmp_path, vault)
    assert ran == list(failing[:2])
    assert _load_applied(tmp_path) == set(_all_but(*failing[1:]))
