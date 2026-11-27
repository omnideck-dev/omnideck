"""The list_available_skills meta-tool."""

from collections.abc import Callable

from ._policy import is_reserved_skill_id
from ._store import SkillLookup


def make_list_skills_tool(skills: SkillLookup) -> Callable[[], str]:
    """Build the model-facing tool that lists the skills an agent can load."""

    def list_available_skills() -> str:
        """List all skills that can be loaded with load_skill.

        A skill whose categories grant no tools right now (e.g. its capability isn't
        connected, or a feature is off) still appears — it simply loads no tools until then.

        Returns:
            A formatted list of skill names and descriptions.
        """
        records = [r for r in skills.list() if not is_reserved_skill_id(r.id)]
        if not records:
            return "No skills available."
        lines = [f"  - {r.name}: {r.description}" for r in records]
        return "Available skills:\n" + "\n".join(lines)

    return list_available_skills
