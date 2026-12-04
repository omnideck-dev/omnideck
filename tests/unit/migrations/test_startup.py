"""Upgrade/history regression tests for the one pre-service migration barrier."""

import errno
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from migrations import bootstrap
from tests.unit.migrations.support import MIGRATION_NAMES, run_bootstrap

pytestmark = pytest.mark.unit

_HISTORICAL_APP_IDS = [name for name in MIGRATION_NAMES if name[:3].isdigit() and int(name[:3]) <= 15]


def _load_applied(directory):
    return set(json.loads((directory / ".migrations.json").read_text()))


def _save_applied(directory, applied):
    (directory / ".migrations.json").write_text(json.dumps(sorted(applied), indent=2))


def _all_but(*names):
    return set(MIGRATION_NAMES) - set(names)


def _open_reader_pipe(path, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return os.fdopen(os.open(path, os.O_WRONLY | os.O_NONBLOCK), "w")
        except OSError as error:
            if error.errno != errno.ENXIO or time.monotonic() > deadline:
                raise
            time.sleep(0.01)


def _break_vault(vault):
    (vault / "creds").mkdir(parents=True, exist_ok=True)
    (vault / "creds" / "broken.meta").write_text("not json")


def test_concurrent_startup_attempts_do_not_execute_the_same_step_twice(tmp_path, ran):
    vault = tmp_path / "vault"
    _save_applied(tmp_path, _all_but("014_software_updates_setting"))
    settings = tmp_path / "settings.json"
    os.mkfifo(settings)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run_bootstrap, tmp_path, vault)
        with _open_reader_pipe(settings) as blocked_reader:
            second = pool.submit(run_bootstrap, tmp_path, vault)
            blocked_reader.write(json.dumps({"software_updates_automatic": True, "software_updates_notify": True}))
        first.result(timeout=5)
        second.result(timeout=5)
    assert ran == ["014_software_updates_setting"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores directory write permissions")
def test_interrupted_history_import_never_executes_old_steps(tmp_path, ran):
    vault = tmp_path / "vault"
    vault.mkdir()
    _save_applied(tmp_path, _all_but("014_software_updates_setting"))
    _save_applied(vault, {"old_broker"})

    (tmp_path / ".migrations.lock").touch()
    tmp_path.chmod(0o555)
    try:
        with pytest.raises(OSError):
            run_bootstrap(tmp_path, vault)
    finally:
        tmp_path.chmod(0o755)
    assert ran == []
    assert _load_applied(tmp_path) == _all_but("014_software_updates_setting")
    run_bootstrap(tmp_path, vault)
    assert ran == ["014_software_updates_setting"]
    assert _load_applied(tmp_path) == set(MIGRATION_NAMES) | {"broker:old_broker"}


def test_all_historical_steps_are_skipped_and_only_new_steps_run(tmp_path, ran):
    vault = tmp_path / "vault"
    vault.mkdir()
    app_ids = _HISTORICAL_APP_IDS
    assert len(app_ids) == 15
    _save_applied(tmp_path, set(app_ids) | {"unknown_old_app_step"})
    _save_applied(vault, {"001_operation_grants", "unknown_old_broker_step"})
    old_vault_bytes = (vault / ".migrations.json").read_bytes()

    run_bootstrap(tmp_path, vault)
    snapshot = (tmp_path / ".migrations.json").read_bytes()
    run_bootstrap(tmp_path, vault)
    assert ran == ["016_connection_tool_categories", "016_connection_tool_categories_cleanup"]
    assert (tmp_path / ".migrations.json").read_bytes() == snapshot
    assert (vault / ".migrations.json").read_bytes() == old_vault_bytes
    assert {"unknown_old_app_step", "broker:unknown_old_broker_step"} <= _load_applied(tmp_path)


@pytest.mark.parametrize("store", ["app", "vault"])
@pytest.mark.parametrize("raw", ["broken", "{}", '"one"', "[1]", "[null]", '[""]'])
def test_corrupt_history_never_runs_any_migration(tmp_path, ran, store, raw):
    vault = tmp_path / "vault"
    vault.mkdir()
    path = (tmp_path if store == "app" else vault) / ".migrations.json"
    path.write_text(raw)
    with pytest.raises(ValueError):
        run_bootstrap(tmp_path, vault)
    assert ran == []
    assert path.read_text() == raw


def test_failed_cross_store_step_preserves_import_and_retries_only_pending(tmp_path, ran):
    vault = tmp_path / "vault"
    vault.mkdir()
    pending = ("014_software_updates_setting", "broker:001_operation_grants")
    _save_applied(tmp_path, _all_but(*pending))
    _save_applied(vault, {"old_broker"})
    _break_vault(vault)

    with pytest.raises(ValueError, match="Cannot migrate connection metadata"):
        run_bootstrap(tmp_path, vault)
    assert _load_applied(tmp_path) == _all_but("broker:001_operation_grants") | {"broker:old_broker"}
    (vault / "creds" / "broken.meta").unlink()
    run_bootstrap(tmp_path, vault)
    run_bootstrap(tmp_path, vault)
    assert ran == [*pending, "broker:001_operation_grants"]
    assert _load_applied(tmp_path) == set(MIGRATION_NAMES) | {"broker:old_broker"}


def test_real_vault_then_category_migration_without_running_broker(tmp_path):
    vault = tmp_path / "vault"
    creds = vault / "creds"
    creds.mkdir(parents=True)
    _save_applied(tmp_path, set(_HISTORICAL_APP_IDS))
    meta = {
        "version": 2,
        "id": "work",
        "slug": "gmail",
        "label": "Work",
        "added_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
        "permissions": {"email": "r"},
    }
    (creds / "work.meta").write_text(json.dumps(meta))
    (creds / "work.enc").write_bytes(b"ciphertext sentinel")
    (vault / ".master-key").write_bytes(b"key sentinel")
    skills = tmp_path / "skills"
    skills.mkdir()
    (skills / "mail.json").write_text('{"tool_categories":["email","memory"]}')
    run_bootstrap(tmp_path, tmp_path / "vault")
    assert json.loads((creds / "work.meta").read_text())["version"] == 3
    assert json.loads((skills / "mail.json").read_text())["tool_categories"] == ["integration:work", "memory"]
    assert (creds / "work.enc").read_bytes() == b"ciphertext sentinel"
    assert (vault / ".master-key").read_bytes() == b"key sentinel"
    snapshot = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}
    run_bootstrap(tmp_path, tmp_path / "vault")
    assert snapshot == {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("fail", [False, True])
def test_bootstrap_restores_separate_owners_even_after_failure(tmp_path, monkeypatch, fail):
    state, vault = tmp_path / "state", tmp_path / "state" / "vault"
    external = tmp_path / "outside"
    external.mkdir()
    (external / "untouched").touch()
    vault.mkdir(parents=True)
    _save_applied(state, _all_but("broker:001_operation_grants"))
    (state / "skill.json").write_text("{}")
    (vault / "meta").write_text("{}")
    (state / "link").symlink_to(external, target_is_directory=True)
    if fail:
        _break_vault(vault)

    chowns = []
    monkeypatch.setattr(os, "chown", lambda path, uid, gid, **kw: chowns.append((Path(path), uid, gid, kw)))
    kwargs = dict(container_home=tmp_path / "home", app_uid=1000, app_gid=1000, broker_uid=1001, broker_gid=1001)
    if fail:
        with pytest.raises(ValueError, match="Cannot migrate connection metadata"):
            bootstrap(state, vault, **kwargs)
    else:
        bootstrap(state, vault, **kwargs)
    assert (vault / "meta", 1001, 1001, {"follow_symlinks": False}) in chowns
    assert (state / "skill.json", 1000, 1000, {"follow_symlinks": False}) in chowns
    assert not any(path == external or external in path.parents for path, *_ in chowns)
    assert not any(uid == 1000 and (path == vault or vault in path.parents) for path, uid, *_ in chowns)
    assert vault.stat().st_mode & 0o777 == 0o700


def test_entrypoint_has_failure_stopping_barrier_before_services():
    root = Path(__file__).resolve().parents[3]
    script = (root / "container/entrypoint.sh").read_text()
    barrier = script.index("python3.12 -m migrations || exit 1")
    assert barrier < script.index("\nXvfb ")
    assert barrier < script.index("gosu broker python3.12 -m supervisor")
    assert barrier < script.index("gosu omnideck python3.12 main.py")
    assert "run_vault_migrations" not in (root / "supervisor/_lifecycle.py").read_text()
    assert "_run_data_migrations" not in (root / "server/_aiohttp_app.py").read_text()
