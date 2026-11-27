"""Shared fixtures for artifacts-index unit tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from artifacts import record_artifact
from settings import load_config


@pytest.fixture()
def vc_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the index file and the virtual-computer home at temp dirs.

    Returns the VC home dir so tests can create real files there and exercise
    reconcile / delete / prune against actual on-disk state.
    """
    home = tmp_path / "vc"
    home.mkdir()
    monkeypatch.setattr(load_config().virtual_computer, "home_dir", str(home))
    return home


@pytest.fixture()
def make_file(vc_home: Path):
    """Factory: create a file under the VC home, return its absolute path."""
    def _make(name: str) -> str:
        p = vc_home / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("data", encoding="utf-8")
        return str(p)

    return _make


@pytest.fixture()
def record_file(make_file):
    """Factory: create a file under the VC home and index it; return its path."""
    def _record(conv: str, name: str, *, timestamp: str, filename: str | None = None) -> str:
        path = make_file(name)
        record_artifact(
            conversation_id=conv,
            path=path,
            filename=filename or name,
            content_type="text/markdown",
            agent_name="Claude",
            sent_at=timestamp,
        )
        return path

    return _record
