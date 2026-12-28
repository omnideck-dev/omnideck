"""Migration 018: give every saved agent profile a compaction threshold."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from agents import AgentProfile

logger = logging.getLogger(__name__)


def migrate(state_dir: Path) -> None:
    """Fill the default compaction threshold into saved profiles that have none."""
    default = AgentProfile.model_fields["compaction_threshold"].default
    for path in sorted((state_dir / "agent_profiles").glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("Corrupt %s, skipping migration 018", path)
            continue
        if not isinstance(record, dict) or record.get("compaction_threshold") is not None:
            continue
        record["compaction_threshold"] = default
        path.write_text(json.dumps(record, indent=2), encoding="utf-8")
