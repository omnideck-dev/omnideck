"""Skill system: stored skill records, skill policy, and the skill meta-tools.

A skill record names the tool categories it grants. Turning those ids into
tools belongs to the tool catalog, which sits above this package.
"""

from ._policy import (
    SESSION_GOAL_SKILL_ID,
    grants_restricted_tool_category,
    is_legacy_tool_category,
    is_reserved_skill_id,
    is_restricted_tool_category,
    strip_reserved_skills,
)
from ._store import SkillLookup, SkillRecord, SkillStore
from ._tools import make_list_skills_tool

__all__ = [
    "SESSION_GOAL_SKILL_ID",
    "SkillLookup",
    "SkillRecord",
    "SkillStore",
    "grants_restricted_tool_category",
    "is_legacy_tool_category",
    "is_reserved_skill_id",
    "is_restricted_tool_category",
    "make_list_skills_tool",
    "strip_reserved_skills",
]
