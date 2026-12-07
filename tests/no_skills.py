"""A skill resolver for agents that never load a skill."""

from tool_schemas import Skill


async def no_skills(_name: str) -> Skill | None:
    """Find no skill for any name."""
    return None
