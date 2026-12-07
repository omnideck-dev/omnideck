"""Run one migration through the real runner by marking every other one applied."""

from __future__ import annotations

import json
import os
from pathlib import Path

from migrations import bootstrap

MIGRATION_NAMES = (
    "001_task_agent_to_profile",
    "002_install_default_profiles",
    "003_vision_settings",
    "004_rename_num_ctx",
    "005_multi_provider",
    "006_install_default_skills",
    "007_events_first",
    "008_scrub_browser_screenshots",
    "009_terminal_sidecar",
    "010_backfill_artifacts_index",
    "011_seed_welcome_conversation",
    "012_computron_path_rename",
    "013_goals_to_routines",
    "014_software_updates_setting",
    "015_browser_profiles",
    "broker:001_operation_grants",
    "016_connection_tool_categories",
    "016_connection_tool_categories_cleanup",
    "017_model_aware_role_defaults",
    "018_compaction_threshold_setting",
)

LEDGER = ".migrations.json"


def mark_applied(state_dir: Path, names: set[str] | frozenset[str] | tuple[str, ...]) -> None:
    (state_dir / LEDGER).write_text(json.dumps(sorted(names)), encoding="utf-8")


def container_home(state_dir: Path) -> Path:
    """The virtual computer home that ``run_bootstrap`` gives the migrations."""
    return state_dir.parent / f"{state_dir.name}-home"


def run_bootstrap(state_dir: Path, vault_dir: Path) -> None:
    uid, gid = os.getuid(), os.getgid()
    bootstrap(
        state_dir, vault_dir, container_home=container_home(state_dir),
        app_uid=uid, app_gid=gid, broker_uid=uid, broker_gid=gid,
    )


def run_migration(name: str, state_dir: Path) -> None:
    """Run only ``name`` against ``state_dir`` and leave no ledger behind."""
    assert name in MIGRATION_NAMES
    vault_dir = state_dir.parent / f"{state_dir.name}-vault"
    mark_applied(state_dir, tuple(n for n in MIGRATION_NAMES if n != name))
    try:
        run_bootstrap(state_dir, vault_dir)
    finally:
        (state_dir / LEDGER).unlink(missing_ok=True)
        (state_dir / ".migrations.lock").unlink(missing_ok=True)
