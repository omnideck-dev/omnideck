"""Shared fixtures for artifacts-index unit tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from artifacts import ArtifactStore


@pytest.fixture()
def vc_home(tmp_path: Path) -> Path:
    home = tmp_path / "vc"
    home.mkdir()
    return home


@pytest.fixture()
def store(tmp_path: Path, vc_home: Path) -> ArtifactStore:
    return ArtifactStore(tmp_path / "index", vc_home)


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
def record_file(store: ArtifactStore, make_file):
    """Factory: create a file under the VC home and index it; return its entry."""
    def _record(conv: str, name: str, *, timestamp: str, filename: str | None = None):
        path = make_file(name)
        return store.record(
            conversation_id=conv,
            path=path,
            filename=filename or name,
            content_type="text/markdown",
            agent_name="Claude",
            sent_at=timestamp,
        )

    return _record
