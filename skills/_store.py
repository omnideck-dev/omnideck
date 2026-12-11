"""Skill record registry and persistence.

A SkillRecord is the stored form of a skill: prompt text plus the tool category ids
it grants — no live tool callables. Records are JSON files in the state folder,
one per id. ``id`` is the stable key referenced by profiles and conversations;
``name`` is the editable display field and must stay unique so the LLM-facing
``load_skill(name)`` is unambiguous.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class SkillRecord(BaseModel):
    """A stored, user-editable skill: a prompt plus the tool categories it grants."""

    id: str
    name: str
    description: str = ""
    prompt: str = ""
    tool_categories: list[str] = Field(default_factory=list)


class SkillLookup(Protocol):
    """Read-only access to saved skill records."""

    def get(self, skill_id: str) -> SkillRecord | None: ...

    def get_by_name(self, name: str) -> SkillRecord | None: ...

    def list(self) -> list[SkillRecord]: ...


class SkillStore:
    """Skill records saved as one JSON file each inside a folder."""

    def __init__(self, directory: Path) -> None:
        self._directory = Path(directory)

    def _load_all(self) -> dict[str, SkillRecord]:
        records: dict[str, SkillRecord] = {}
        if not self._directory.is_dir():
            return records
        for f in sorted(self._directory.glob("*.json")):
            try:
                record = SkillRecord.model_validate(json.loads(f.read_text()))
                records[record.id] = record
            except (OSError, ValueError):
                logger.warning("Failed to load skill record %s", f.name)
        return records

    def list(self) -> list[SkillRecord]:
        """All skill records, sorted by name."""
        return sorted(self._load_all().values(), key=lambda r: r.name)

    def get(self, skill_id: str) -> SkillRecord | None:
        """Look up a skill record by id, or None if unknown."""
        return self._load_all().get(skill_id)

    def get_by_name(self, name: str) -> SkillRecord | None:
        """Look up a skill record by its unique name, or None if unknown."""
        return next((r for r in self._load_all().values() if r.name == name), None)

    def save(self, record: SkillRecord) -> SkillRecord:
        """Persist a skill record as ``{id}.json``.

        Rejects a name already used by a different record. Renaming a record
        keeps its id, so reusing the same id is fine.
        """
        for other in self._load_all().values():
            if other.id != record.id and other.name == record.name:
                msg = f"skill name {record.name!r} is already in use"
                raise ValueError(msg)
        self._directory.mkdir(parents=True, exist_ok=True)
        (self._directory / f"{record.id}.json").write_text(json.dumps(record.model_dump(), indent=2))
        return record

    def delete(self, skill_id: str) -> bool:
        """Delete a skill record. Returns False if it didn't exist."""
        path = self._directory / f"{skill_id}.json"
        if path.exists():
            path.unlink()
            return True
        return False


__all__ = [
    "SkillLookup",
    "SkillRecord",
    "SkillStore",
]
