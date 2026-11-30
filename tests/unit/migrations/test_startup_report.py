"""The startup contract exposes a failed step, never saved data or credentials."""

import json
import os

import pytest

from migrations import bootstrap
from tests.unit.migrations.support import MIGRATION_NAMES, mark_applied

PREFIX = "OMNIDECK_STARTUP "


def events(capsys):
    return [json.loads(line.removeprefix(PREFIX)) for line in capsys.readouterr().err.splitlines() if line.startswith(PREFIX)]


def _bootstrap(tmp_path):
    uid, gid = os.getuid(), os.getgid()
    bootstrap(tmp_path / "state", tmp_path / "vault", app_uid=uid, app_gid=gid, broker_uid=uid, broker_gid=gid)


def _applied(tmp_path):
    path = tmp_path / "state" / ".migrations.json"
    return set(json.loads(path.read_text())) if path.exists() else set()


def test_failed_step_reports_safe_diagnostics_and_retry_clears_failure(tmp_path, capsys):
    (tmp_path / "state").mkdir()
    mark_applied(tmp_path / "state", tuple(name for name in MIGRATION_NAMES if name != "broker:001_operation_grants"))
    broken = tmp_path / "vault" / "creds" / "work.meta"
    broken.parent.mkdir(parents=True)
    broken.write_text("secret-token and private record contents")

    with pytest.raises(ValueError, match="Cannot migrate connection metadata"):
        _bootstrap(tmp_path)
    failed = events(capsys)
    assert [event["status"] for event in failed] == ["starting", "failed"]
    assert all(event["phase"] == "migrations" for event in failed)
    assert failed[-1]["code"] == "MIGRATION_FAILED"
    assert failed[-1]["step"] == "broker:001_operation_grants"
    assert "secret-token" not in json.dumps(failed)
    assert "broker:001_operation_grants" not in _applied(tmp_path)

    broken.unlink()
    _bootstrap(tmp_path)
    recovered = events(capsys)
    assert [event["status"] for event in recovered] == ["starting", "complete"]
    assert all(event["phase"] == "migrations" for event in recovered)
    assert recovered[0]["timestamp"] > failed[-1]["timestamp"]
    assert _applied(tmp_path) == set(MIGRATION_NAMES)


def test_invalid_history_reports_history_step_without_record_contents(tmp_path, capsys):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / ".migrations.json").write_text("private invalid history")
    with pytest.raises(ValueError):
        _bootstrap(tmp_path)
    failed = events(capsys)[-1]
    assert failed["step"] == "migration_history"
    assert failed["code"] == "MIGRATION_FAILED"
    assert "private" not in json.dumps(failed)
