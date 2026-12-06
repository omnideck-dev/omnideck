"""Disk-backed key-value scratchpad for agent sessions.

Agents use these tools to take notes during multi-step tasks (e.g. remembering
which card was at which position in a match game, or saving key findings from
tool results before they get cleared from context).

Backed by a JSON file per conversation at
``<conversations folder>/{conv_id}/scratchpad.json``. Every read and write goes
to disk so notes from other agents in the same conversation are visible at once
and the scratchpad can be inspected externally.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


class Scratchpad:
    """The scratchpad tools, one note file per conversation.

    Args:
        conversations_dir: The folder holding every conversation's folder.
        conversation_id: Returns the id of the conversation the current tool call belongs to.
    """

    def __init__(self, conversations_dir: Path, *, conversation_id: Callable[[], str | None]) -> None:
        self._conversations_dir = conversations_dir
        self._conversation_id = conversation_id

    def _path(self) -> Path:
        return self._conversations_dir / (self._conversation_id() or "default") / "scratchpad.json"

    def _load(self, path: Path) -> dict[str, str]:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            logger.exception("Failed to load scratchpad from %s", path)
            return {}

    async def save_to_scratchpad(self, key: str, value: str) -> dict[str, object]:
        """Store a key-value pair in the scratchpad for this conversation.

        Use this to remember intermediate results during multi-step tasks. The
        scratchpad persists to disk and can be inspected externally.

        Args:
            key: Short identifier for the note (e.g. "card_3_position", "step_result").
            value: The value to remember.

        Returns:
            Confirmation dict with status and stored key/value.
        """
        path = self._path()
        pad = self._load(path)
        pad[key] = value
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(pad, indent=2), encoding="utf-8")
        tmp.replace(path)
        logger.debug("Scratchpad save: %s = %r (%s)", key, value, path)
        return {"status": "ok", "key": key, "value": value}

    async def recall_from_scratchpad(self, key: str | None = None) -> dict[str, object]:
        """Recall a value from the scratchpad, or all stored items.

        Always reads from disk so cross-agent writes are visible immediately.

        Args:
            key: The key to look up. Pass None (or omit) to retrieve all stored
                key-value pairs.

        Returns:
            Dict with the requested value, all items, or a not_found status.
        """
        pad = self._load(self._path())
        if key is None:
            return {"status": "ok", "items": dict(pad)}
        if key in pad:
            return {"status": "ok", "key": key, "value": pad[key]}
        return {"status": "not_found", "key": key}
