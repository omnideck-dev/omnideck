"""Skill system: stored skill records, skill policy, and the skill meta-tools.

A skill record names the tool categories it grants. Turning those ids into
tools belongs to the tool catalog, which sits above this package.
"""

from agent_core.skills import Skill
from ._policy import is_reserved_skill_id, is_restricted_tool_category
from ._store import SkillRecord, get_skill_record, list_skill_records
from ._tools import list_available_skills, load_skill

__all__ = [
    "Skill",
    "SkillRecord",
    "get_skill_record",
    "is_reserved_skill_id",
    "is_restricted_tool_category",
    "list_available_skills",
    "list_skill_records",
    "load_skill",
]
