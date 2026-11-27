"""Tests for migration 011: seed the welcome conversation on a fresh install."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from artifacts import ArtifactStore
from conversations import ConversationFiles
from settings import SettingsFile, load_config
from tests.unit.migrations.support import run_migration

pytestmark = pytest.mark.unit

WELCOME_ID = "welcome-to-omnideck"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch) -> SimpleNamespace:
    vc_home = tmp_path / "vc"
    vc_home.mkdir()
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setattr(load_config().virtual_computer, "home_dir", str(vc_home))
    return SimpleNamespace(
        state_dir=state_dir,
        vc_home=vc_home,
        files=ConversationFiles(state_dir / "conversations"),
        artifacts=ArtifactStore(state_dir / "artifacts", vc_home),
        settings=SettingsFile(state_dir),
    )


def migrate(state_dir: Path) -> None:
    run_migration("011_seed_welcome_conversation", state_dir)


def test_fresh_install_seeds_pinned_welcome_conversation(env, tmp_path: Path) -> None:
    env.settings.save({"default_agent": "helper"})

    migrate(env.state_dir)

    assert env.files.conversation_exists(WELCOME_ID)
    (summary,) = env.files.list_conversations()
    assert summary.conversation_id == WELCOME_ID
    assert summary.pinned is True
    assert summary.title
    assert env.files.load_conversation_profile(WELCOME_ID) == "helper"
    assert env.files.load_preview_state(WELCOME_ID)["open_files"]
    assert not (tmp_path / "conversations").exists()


def test_fresh_install_without_default_agent_uses_omnideck(env) -> None:
    migrate(env.state_dir)
    assert env.files.load_conversation_profile(WELCOME_ID) == "omnideck"


def test_seeded_files_are_indexed_as_present_artifacts(env) -> None:
    migrate(env.state_dir)

    entries = env.artifacts.list(WELCOME_ID)
    assert entries
    assert {v.status for v in env.artifacts.reconcile(entries)} == {"present"}
    assert all(Path(e.path).is_relative_to(env.vc_home) for e in entries)


def test_existing_install_is_left_alone(env) -> None:
    env.settings.save({"setup_complete": True})

    migrate(env.state_dir)

    assert env.files.list_conversations() == []
    assert env.artifacts.count() == 0
    assert list(env.vc_home.iterdir()) == []


def test_existing_welcome_conversation_is_not_overwritten(env) -> None:
    env.files.ensure_conversation(WELCOME_ID, title="Mine", profile_id="me")

    migrate(env.state_dir)

    assert env.files.load_events(WELCOME_ID) == []
    assert env.files.load_conversation_metadata(WELCOME_ID)["title"] == "Mine"
