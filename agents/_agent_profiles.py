"""Agent profile registry and persistence.

An AgentProfile bundles model, system prompt, skills, and inference
parameters into a reusable configuration. Profiles are stored as JSON
files in the state folder.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

OMNIDECK_ID = "omnideck"


class AgentProfile(BaseModel):
    """A reusable agent configuration."""

    id: str
    name: str
    description: str = ""
    icon: str = "bi-robot"
    enabled: bool = True
    system_prompt: str = ""
    provider: str = ""
    model: str = ""
    skills: list[str] = Field(default_factory=list)
    tool_categories: list[str] = Field(default_factory=list)
    browser_profile_id: str | None = None
    allow_spawn: bool = True
    allow_load_skills: bool = True
    temperature: float | None = None
    top_k: int | None = None
    top_p: float | None = None
    repeat_penalty: float | None = None
    num_predict: int | None = None
    think: bool | None = None
    reasoning_effort: str | None = None
    reasoning_summary: str | None = None
    thinking_budget: str | None = None
    context_window: int | None = None
    compaction_threshold: float | None = None
    max_iterations: int | None = None

class ProfileLookup(Protocol):
    """Read-only access to saved agent profiles."""

    def get(self, profile_id: str) -> AgentProfile | None: ...

    def list(self, include_disabled: bool = False) -> list[AgentProfile]: ...


class AgentProfileStore:
    """Agent profiles saved as one JSON file each inside a folder."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)

    def _load_all(self) -> dict[str, AgentProfile]:
        profiles: dict[str, AgentProfile] = {}
        if not self.directory.is_dir():
            return profiles
        for f in sorted(self.directory.glob("*.json")):
            try:
                data = json.loads(f.read_text())
                data.pop("system", None)
                profile = AgentProfile.model_validate(data)
                profiles[profile.id] = profile
            except Exception:
                logger.warning("Failed to load agent profile %s", f.name)
        return profiles

    def _write(self, profile: AgentProfile) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / f"{profile.id}.json").write_text(json.dumps(profile.model_dump(), indent=2))

    def list(self, include_disabled: bool = False) -> list[AgentProfile]:
        """Return agent profiles, Omnideck first and the rest sorted by name.

        Args:
            include_disabled: Whether to include profiles with ``enabled=False``.
        """
        profiles = self._load_all()
        result: list[AgentProfile] = []
        if OMNIDECK_ID in profiles:
            result.append(profiles.pop(OMNIDECK_ID))
        result.extend(sorted(profiles.values(), key=lambda p: p.name))
        if not include_disabled:
            result = [p for p in result if p.enabled]
        return result

    def get(self, profile_id: str) -> AgentProfile | None:
        """Look up a profile by ID."""
        return self._load_all().get(profile_id)

    def default(self, default_id: str) -> AgentProfile:
        """Return the profile the user chose as the app-wide default agent."""
        profile = self.get(default_id)
        if profile is None:
            msg = f"Default agent profile '{default_id}' not found — run setup wizard"
            raise RuntimeError(msg)
        return profile

    def save(self, profile: AgentProfile) -> AgentProfile:
        """Save a profile to disk."""
        self._write(profile)
        return profile

    def apply_llm_config(
        self,
        model: str,
        *,
        provider: str | None = None,
        context_window: int | None = None,
    ) -> None:
        """Stamp the chosen LLM config onto profiles that don't have a model yet.

        Profiles that already have a model are left alone.
        """
        for profile in self._load_all().values():
            if not profile.model:
                updates: dict = {"model": model}
                if provider is not None:
                    updates["provider"] = provider
                if context_window is not None:
                    updates["context_window"] = context_window
                self._write(profile.model_copy(update=updates))
                logger.info("Applied model '%s' to profile '%s'", model, profile.id)

    def delete(self, profile_id: str) -> bool:
        """Delete a profile. Returns False if not found."""
        if self.get(profile_id) is None:
            return False
        path = self.directory / f"{profile_id}.json"
        if path.exists():
            path.unlink()
            return True
        return False

    def duplicate(self, profile_id: str, new_name: str | None = None) -> AgentProfile:
        """Duplicate a profile with a new ID and name."""
        source = self.get(profile_id)
        if source is None:
            msg = f"Profile '{profile_id}' not found"
            raise ValueError(msg)
        name = new_name or f"{source.name} (copy)"
        return self.save(source.model_copy(update={"id": uuid4().hex[:12], "name": name}))


__all__ = [
    "OMNIDECK_ID",
    "AgentProfile",
    "AgentProfileStore",
    "ProfileLookup",
]
