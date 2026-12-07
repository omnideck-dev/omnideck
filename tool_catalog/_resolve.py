"""Resolve stored skill records into runtime skills.

A SkillRecord names the tool categories a skill grants; resolution turns those
ids into live tool callables (via ``tool_categories``) and bundles them into a
runtime Skill (prompt + tools).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from tool_schemas import Skill
from skills import SkillLookup, SkillRecord, is_restricted_tool_category
from tool_catalog._categories import ToolCategory

logger = logging.getLogger(__name__)


async def resolve_skill(
    skill_id: str, *, skills: SkillLookup, categories: Mapping[str, ToolCategory],
) -> Skill | None:
    """Resolve a skill record by id into a runtime Skill, or None if unknown."""
    return _resolve(skills.get(skill_id), categories)


async def resolve_skill_by_name(
    name: str, *, skills: SkillLookup, categories: Mapping[str, ToolCategory],
) -> Skill | None:
    """Resolve a skill record by its unique name, or None if unknown."""
    return _resolve(skills.get_by_name(name), categories)


def _resolve(record: SkillRecord | None, categories: Mapping[str, ToolCategory]) -> Skill | None:
    """Build a runtime Skill from a record, mapping its tool categories to tools."""
    if record is None:
        return None
    tools: list[Callable[..., Any]] = []
    for cid in record.tool_categories:
        if is_restricted_tool_category(cid):
            logger.warning("skill %r cannot grant restricted tool category %r", record.id, cid)
            continue
        category = categories.get(cid)
        if category is None:
            logger.warning("skill grants unknown tool category %r", cid)
            continue
        tools.extend(category.tools)
    return Skill(id=record.id, name=record.name, description=record.description, prompt=record.prompt, tools=tools)


__all__ = [
    "resolve_skill",
    "resolve_skill_by_name",
]
