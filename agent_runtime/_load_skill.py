"""The load_skill meta-tool, which adds a skill to the running agent."""

import logging
from collections.abc import Awaitable, Callable

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from agent_core import get_active_agent_capabilities
from skills import SkillLookup, is_reserved_skill_id

logger = logging.getLogger(__name__)

_console = Console(stderr=True)


def _log_skill_loaded(skill_name: str, description: str, new_tools: list[str]) -> None:
    """Print a Rich panel when a skill is loaded."""
    body = Text()
    body.append("skill: ", style="bold")
    body.append(skill_name, style="bright_magenta")
    body.append(f"  ({description})", style="dim")
    if new_tools:
        body.append(f"\ntools: ", style="bold")
        body.append(", ".join(new_tools), style="bright_magenta")
    else:
        body.append("\ntools: ", style="bold")
        body.append("(none — guidance only)", style="dim")

    _console.print(
        Panel(
            body,
            title="[bold bright_magenta]⚡ Skill Loaded[/bold bright_magenta]",
            border_style="bright_magenta",
            expand=False,
        )
    )


def _log_skill_already_loaded(skill_name: str) -> None:
    """Print a dim panel when a skill is requested but already loaded."""
    body = Text()
    body.append(skill_name, style="bright_magenta")
    body.append("  (already loaded)", style="dim")

    _console.print(
        Panel(
            body,
            title="[bold dim]⚡ Skill[/bold dim]",
            border_style="dim",
            expand=False,
        )
    )


def _log_skill_error(skill_name: str, error: str) -> None:
    """Print a red panel when a skill load fails."""
    body = Text()
    body.append("skill: ", style="bold")
    body.append(skill_name, style="red")
    body.append(f"\nerror: ", style="bold")
    body.append(error, style="red")

    _console.print(
        Panel(
            body,
            title="[bold red]⚡ Skill Error[/bold red]",
            border_style="red",
            expand=False,
        )
    )


def make_load_skill_tool(skills: SkillLookup) -> Callable[[str], Awaitable[str]]:
    """Build the model-facing tool that loads a skill into the running agent."""

    def available_skill_names() -> list[str]:
        return [r.name for r in skills.list() if not is_reserved_skill_id(r.id)]

    async def load_skill(name: str) -> str:
        """Load a skill to gain its tools and capabilities.

        Call list_available_skills() first to see what is available.
        Already-loaded skills return instantly without duplication.

        Args:
            name: Skill name from the catalog.

        Returns:
            Confirmation message, or an error message.
        """
        agent_capabilities = get_active_agent_capabilities()
        if agent_capabilities is None:
            return "Error: no active skill scope (internal error)"
        resolver = agent_capabilities.skill_resolver
        if resolver is None:
            return "Error: no skill resolver for this agent (internal error)"

        record = skills.get_by_name(name)
        if record is not None and is_reserved_skill_id(record.id):
            record = None
        skill = await resolver(name) if record is not None else None
        if skill is None:
            available = ", ".join(available_skill_names())
            error_msg = f"Unknown skill '{name}'. Available: {available}"
            _log_skill_error(name, error_msg)
            return error_msg

        if skill.id in agent_capabilities.skill_ids:
            _log_skill_already_loaded(name)
            return f"Skill '{name}' is already loaded."

        agent_capabilities.load(skill)
        skill_tools = [getattr(t, "__name__", "?") for t in skill.tools]
        _log_skill_loaded(name, skill.description, skill_tools)
        return f"Loaded skill '{name}' ({len(skill_tools)} tools). Instructions added to system prompt."

    return load_skill
