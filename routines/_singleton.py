"""Process-wide ``TaskStore`` singleton.

Lives in its own module so that both ``tasks.__init__`` (the package facade)
and ``tasks._tools`` (an internal module) can import ``get_store`` without
creating a circular import through the package root.
"""

from __future__ import annotations

from pathlib import Path

from settings import load_config
from routines._file_store import ROUTINES_SUBDIR, FileTaskStore
from routines._store import TaskStore

_stores: dict[Path, TaskStore] = {}


def get_store() -> TaskStore:
    """Return the task store for the configured routines folder, creating it on first access."""
    cfg = load_config()
    routines_dir = Path(cfg.routines.routines_dir or Path(cfg.settings.home_dir) / ROUTINES_SUBDIR)
    store = _stores.get(routines_dir)
    if store is None:
        store = _stores[routines_dir] = FileTaskStore(routines_dir, default_timezone=cfg.routines.timezone)
    return store
