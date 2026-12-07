"""Tool for listing available agent profiles."""

from collections.abc import Callable

from agents._agent_profiles import ProfileLookup


def make_list_profiles_tool(profiles: ProfileLookup) -> Callable[[], str]:
    """Build the model-facing tool that lists the enabled agent profiles."""

    def list_agent_profiles() -> str:
        """List all available agent profiles that can be used with spawn_agent.

        Returns:
            A formatted list of profile IDs, names, and descriptions.
        """
        found = profiles.list()
        if not found:
            return "No agent profiles available."
        lines = [
            f"  - {p.id}: {p.name} — {p.description} (model={p.model}, skills={p.skills})"
            for p in found
        ]
        return "Available agent profiles:\n" + "\n".join(lines)

    return list_agent_profiles
