"""Migration 017: keep only the utility model settings the screen still offers."""

from __future__ import annotations

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_LEGACY_VISION_OPTIONS = {
    "num_ctx": 60000,
    "num_predict": 512,
    "temperature": 0.3,
    "top_k": 20,
}
_LEGACY_COMPACTION_OPTIONS = {
    "num_ctx": 32768,
    "num_predict": 8192,
    "temperature": 0.3,
    "top_k": 20,
}
_REMOVED_OPTIONS = ("temperature", "top_k", "top_p", "repeat_penalty", "num_ctx")


def migrate(state_dir: Path) -> None:
    """Clear legacy option snapshots and drop the options the screen no longer offers."""
    path = state_dir / "settings.json"
    if not path.exists():
        return

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        logger.warning("Corrupt %s, skipping migration 017", path)
        return

    changed = False
    if data.get("vision_options") == _LEGACY_VISION_OPTIONS:
        data["vision_options"] = {}
        changed = True
    if data.get("compaction_options") == _LEGACY_COMPACTION_OPTIONS:
        data["compaction_options"] = {}
        changed = True
    for key in ("vision_options", "compaction_options"):
        options = data.get(key)
        if isinstance(options, dict) and any(option in options for option in _REMOVED_OPTIONS):
            data[key] = {name: value for name, value in options.items() if name not in _REMOVED_OPTIONS}
            changed = True

    if changed:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        logger.info("Reset utility model options in %s", path)
