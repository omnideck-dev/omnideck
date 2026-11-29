"""Persistent key-value memory for COMPUTRON, stored in the app home directory."""

from __future__ import annotations

import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Storage format: {"key": {"value": "...", "hidden": false}}


@dataclass
class MemoryEntry:
    """A single stored memory with its visibility state."""

    value: str
    hidden: bool = False


class MemoryStore:
    """Persistent key-value memories kept in one JSON file.

    Args:
        path: The JSON file the memories are stored in.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def _load_raw(self) -> dict[str, MemoryEntry]:
        if not self._path.exists():
            return {}
        try:
            data: dict[str, Any] = json.loads(self._path.read_text(encoding="utf-8"))
            return {
                k: MemoryEntry(value=str(v["value"]), hidden=bool(v.get("hidden", False)))
                for k, v in data.items()
            }
        except Exception:
            logger.exception("Failed to load memory from %s", self._path)
            return {}

    def _save_raw(self, data: dict[str, MemoryEntry]) -> None:
        path = self._path
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = {k: {"value": e.value, "hidden": e.hidden} for k, e in data.items()}
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, suffix=".tmp", encoding="utf-8") as f:
            json.dump(serialized, f, indent=2, ensure_ascii=False)
            tmp = Path(f.name)
        tmp.replace(path)

    def load_memory(self) -> dict[str, MemoryEntry]:
        """Load all stored memories."""
        return self._load_raw()


    def set_key_hidden(self, key: str, hidden: bool) -> None:
        """Mark a memory key as hidden or visible in the UI."""
        data = self._load_raw()
        if key in data:
            data[key].hidden = hidden
            self._save_raw(data)


    async def remember(self, key: str, value: str) -> dict[str, object]:
        """Store a persistent memory that will be available in all future sessions.

        Use this to remember facts about the user, their preferences, useful context,
        or anything worth recalling later. Memories persist indefinitely.

        Args:
            key: Short identifier for the memory (e.g. "user_timezone", "preferred_language").
            value: The value to remember.

        Returns:
            Confirmation dict with status and stored key/value.
        """
        data = self._load_raw()
        # preserve existing hidden state when updating a key
        existing_hidden = data[key].hidden if key in data else False
        data[key] = MemoryEntry(value=value, hidden=existing_hidden)
        self._save_raw(data)
        logger.info("Memory stored: %s = %r", key, value)
        return {"status": "ok", "key": key, "value": value}


    async def forget(self, key: str) -> dict[str, object]:
        """Remove a stored memory by key.

        Args:
            key: The memory key to delete.

        Returns:
            Confirmation dict with status.
        """
        data = self._load_raw()
        if key not in data:
            return {"status": "not_found", "key": key}
        del data[key]
        self._save_raw(data)
        logger.info("Memory forgotten: %s", key)
        return {"status": "ok", "key": key}
