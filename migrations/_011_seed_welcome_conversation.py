"""Seed the welcome conversation on a fresh install.

Like every migration this runs exactly once, but it only seeds when setup is
still incomplete — a genuine first run. That gives the three properties we
want:

* fresh install (setup not complete) → seeded, once, before the UI lists
  conversations (so it shows in the sidebar without a refresh);
* existing install (setup already complete when this migration first runs)
  → skipped, so upgraders never get it;
* deleted by the user → never comes back, because the migration is marked
  applied and never re-runs (and even a re-run would find setup complete and
  skip).

Runs after ``002_install_default_profiles`` so the profile the welcome
conversation references already exists.
"""

from __future__ import annotations

import logging
from pathlib import Path

from settings import SettingsFile, load_config

logger = logging.getLogger(__name__)


def migrate(state_dir: Path) -> None:
    """Seed the welcome conversation, but only on a fresh install."""
    settings = SettingsFile(state_dir)
    if settings.load().get("setup_complete"):
        # Existing install — don't plant a welcome conversation on upgrade.
        return

    # Lazy import: the seeder pulls in conversations/artifacts/agent_core._events,
    # heavier than a migration module should import at module load.
    from artifacts import ArtifactStore
    from conversations import ConversationFiles
    from migrations._welcome_conversation import seed_welcome_conversation

    try:
        seed_welcome_conversation(
            ConversationFiles(state_dir / "conversations"),
            ArtifactStore(state_dir / "artifacts", Path(load_config().virtual_computer.home_dir)),
            settings,
        )
    except Exception:
        # Seeding is a nice-to-have; never let it fail app startup.
        logger.exception("Failed to seed welcome conversation")
