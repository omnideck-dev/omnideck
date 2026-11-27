"""Tool catalog: every tool an agent can be granted, grouped into categories.

Skills and agent profiles name category ids. This package turns those ids into
tool callables, so it imports the agent tool packages. The skills store sits
below it and never builds tools itself.
"""

from tool_catalog._browser import browser_capability
from tool_catalog._categories import ToolCategory, tool_categories
from tool_catalog._resolve import resolve_skill, resolve_skill_by_name

__all__ = [
    "ToolCategory",
    "browser_capability",
    "resolve_skill",
    "resolve_skill_by_name",
    "tool_categories",
]
