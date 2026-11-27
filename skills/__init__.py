"""Skill system: stored skill records, skill policy, and the skill meta-tools.

A skill record names the tool categories it grants. Turning those ids into
tools belongs to the tool catalog, which sits above this package.
"""

from ._policy import is_reserved_skill_id, is_restricted_tool_category
from ._store import SkillRecord, get_skill_record, list_skill_records
from ._tools import list_available_skills
from ._policy import SESSION_GOAL_SKILL_ID, grants_restricted_tool_category, strip_reserved_skills
from ._store import SKILLS_SUBDIR, delete_skill_record, save_skill_record

__all__ = [
    "SESSION_GOAL_SKILL_ID",
    "SKILLS_SUBDIR",
    "SkillRecord",
    "delete_skill_record",
    "get_skill_record",
    "grants_restricted_tool_category",
    "is_reserved_skill_id",
    "is_restricted_tool_category",
    "list_available_skills",
    "list_skill_records",
    "save_skill_record",
    "strip_reserved_skills",
]
