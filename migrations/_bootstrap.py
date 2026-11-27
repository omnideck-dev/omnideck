"""Container bootstrap: migrate, then restore store owners."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from migrations._runner import run_migrations
from migrations._startup_report import report_migrations


def restore_owner(
    directory: Path, uid: int, gid: int, *, exclude: Path | None = None, root_only: bool = False
) -> None:
    """Restore store ownership without traversing symlinks or the other store."""
    if not root_only or directory.lstat().st_uid == 0:
        os.chown(directory, uid, gid, follow_symlinks=False)
    for root, dirs, files in os.walk(directory, followlinks=False):
        for name in [*dirs, *files]:
            path = Path(root) / name
            if path == exclude:
                dirs.remove(name)
                continue
            if not root_only or path.lstat().st_uid == 0:
                os.chown(path, uid, gid, follow_symlinks=False)


def bootstrap(
    state_dir: Path,
    vault_dir: Path,
    *,
    app_uid: int,
    app_gid: int,
    broker_uid: int,
    broker_gid: int,
    run: Callable[[Path, Path], None] = run_migrations,
) -> None:
    """Run once before privilege drop, repairing write ownership even on failure."""
    state_dir, vault_dir = state_dir.resolve(), vault_dir.resolve()
    if state_dir == vault_dir or vault_dir in state_dir.parents:
        raise ValueError("Application state must not be inside the vault")
    state_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.chmod(0o700)
    try:
        with report_migrations():
            run(state_dir, vault_dir)
    finally:
        # Atomic replacements and new backups created as root must remain usable
        # by the service that owns each store. Do not follow links outside them.
        restore_owner(state_dir, app_uid, app_gid, exclude=vault_dir)
        restore_owner(vault_dir, broker_uid, broker_gid)
