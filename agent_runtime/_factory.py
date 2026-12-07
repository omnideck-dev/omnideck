"""Translate saved profiles and application services into agent core execution inputs."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from agents import AgentProfile, ProfileLookup, make_list_profiles_tool
from agent_core import Agent
from agent_core import AgentCapabilities
from providers import ProviderClient, accepted_options, find_model
from integrations import ConnectionSnapshot
from skills import SkillLookup, is_reserved_skill_id, is_restricted_tool_category, make_list_skills_tool
from tool_catalog import ToolCategory, browser_capability, resolve_skill, resolve_skill_by_name
from tool_schemas import AgentCapability
from tools import MemoryStore

from ._load_skill import make_load_skill_tool

logger = logging.getLogger(__name__)


class ProfileUnavailableError(ValueError):
    """A run asked for an agent profile that is missing or cannot run."""


def profile_agent_name(profile: AgentProfile) -> str:
    """The name an agent run from this profile goes by."""
    return profile.name


@dataclass(frozen=True)
class PreparedAgent:
    """Fresh execution inputs; mutable capabilities are never shared across agents."""

    profile: AgentProfile
    agent: Agent
    capabilities: AgentCapabilities
    client: ProviderClient
    system_prompt: str
    context_window: int


class AgentFactory:
    """Own application policy for profile, capability, and prompt composition."""

    def __init__(
        self,
        *,
        profiles: ProfileLookup,
        skills: SkillLookup,
        tool_categories: Callable[[ConnectionSnapshot], Awaitable[Mapping[str, ToolCategory]]],
        base_tools: Sequence[Callable[..., Any]],
        memory: MemoryStore,
        get_client: Callable[[str], ProviderClient],
    ) -> None:
        self.profiles = profiles
        self._skills = skills
        self._always_on_tools = list(base_tools)
        self._memory = memory
        self._get_client = get_client
        self._tool_categories = tool_categories

    def client(self, name: str) -> ProviderClient:
        """Return the client for the provider connected under ``name``."""
        return self._get_client(name)

    def resolve_profile(self, profile_id: str | None) -> AgentProfile:
        if not profile_id:
            raise ProfileUnavailableError("profile_id is required")
        profile = self.profiles.get(profile_id)
        if profile is None:
            raise ProfileUnavailableError(f"Agent profile '{profile_id}' not found")
        if not profile.provider or not profile.model:
            raise ProfileUnavailableError("No model configured. Select a model in the agent profile settings.")
        return profile

    async def prepare(
        self,
        profile: AgentProfile,
        *,
        spawn_agent: Callable[..., Any],
        name: str | None = None,
        restored_skill_ids: Iterable[str] = (),
        include_memory: bool = False,
        connections: ConnectionSnapshot = (),
    ) -> PreparedAgent:
        agent = self._build_agent(profile, name=name)
        client = self.client(agent.provider)
        agent, context_window = await _apply_model_details(agent, client, profile.context_window or 0)
        capabilities = await self._build_capabilities(
            profile,
            spawn_agent=spawn_agent,
            restored_skill_ids=restored_skill_ids,
            connections=connections,
        )
        instruction = agent.instruction
        memory = self._memory.load_memory() if include_memory else {}
        if memory:
            lines = "\n".join(f"  {key}: {entry.value}" for key, entry in memory.items())
            sep = "─" * 64
            instruction = (
                f"\n── Memory (persisted across sessions) ──────────────────────────\n{lines}\n{sep}\n" + instruction
            )
        return PreparedAgent(profile, agent, capabilities, client, instruction, context_window)

    async def _build_capabilities(
        self,
        profile: AgentProfile,
        *,
        spawn_agent: Callable[..., Any],
        restored_skill_ids: Iterable[str],
        connections: ConnectionSnapshot,
    ) -> AgentCapabilities:
        """Build one run's state from agent settings, capabilities, and skills."""
        categories = await self._tool_categories(connections)

        state = AgentCapabilities(
            self._base_tools(
                allow_spawn=profile.allow_spawn,
                spawn_agent=spawn_agent,
                allow_load_skills=profile.allow_load_skills,
                capabilities=lambda: state,
            ),
            skill_resolver=partial(resolve_skill_by_name, skills=self._skills, categories=categories),
        )
        direct_tools = [
            tool for cid in profile.tool_categories
            if not is_restricted_tool_category(cid) and cid in categories
            for tool in categories[cid].tools
        ]
        state.add_capability(AgentCapability("selected-tools", "Tools", "", direct_tools))
        for skill_id in profile.skills:
            if is_reserved_skill_id(skill_id):
                continue
            skill = await resolve_skill(skill_id, skills=self._skills, categories=categories)
            if skill is None:
                logger.warning(
                    "profile %r references unknown skill %r; skipping",
                    profile.id,
                    skill_id,
                )
                continue
            state.add(skill)

        if profile.browser_profile_id is not None:
            state.add_capability(await browser_capability(categories))

        for skill_id in restored_skill_ids:
            if is_reserved_skill_id(skill_id) or skill_id in state.skill_ids:
                continue
            restored = await resolve_skill(skill_id, skills=self._skills, categories=categories)
            if restored is None:
                logger.warning("loaded skill %r no longer resolves; skipping", skill_id)
                continue
            state.load(restored)
        return state

    def _base_tools(
        self, *, allow_spawn: bool, allow_load_skills: bool, spawn_agent: Callable[..., Any],
        capabilities: Callable[[], AgentCapabilities],
    ) -> list[Callable[..., Any]]:
        """Return always-on tools plus the profile's toggle-gated tool pairs."""
        tools = list(self._always_on_tools)
        if allow_spawn:
            tools += [spawn_agent, make_list_profiles_tool(self.profiles)]
        if allow_load_skills:
            tools += [make_load_skill_tool(self._skills, capabilities), make_list_skills_tool(self._skills)]
        return tools

    @staticmethod
    def _build_agent(
        profile: AgentProfile,
        *,
        name: str | None,
    ) -> Agent:
        """Construct an Agent from a saved profile.

        Args:
            profile: Source profile for model/instruction/inference settings.
            name: Override the Agent name (defaults to the profile name upcased).

        Raises:
            RuntimeError: If the profile has no model configured.
        """
        if not profile.provider or not profile.model:
            msg = f"Profile '{profile.id}' is not fully configured"
            raise RuntimeError(msg)

        raw_options: dict[str, Any] = {
            "num_ctx": profile.context_window,
            "num_predict": profile.num_predict,
            "temperature": profile.temperature,
            "top_k": profile.top_k,
            "top_p": profile.top_p,
            "repeat_penalty": profile.repeat_penalty,
            "reasoning_effort": profile.reasoning_effort,
            "reasoning_summary": profile.reasoning_summary,
            "thinking_budget": profile.thinking_budget,
        }
        options = {k: v for k, v in raw_options.items() if v is not None}

        return Agent(
            name=name or profile_agent_name(profile),
            instruction=profile.system_prompt,
            provider=profile.provider,
            model=profile.model,
            think=profile.think or False,
            options=options,
        )


async def _apply_model_details(agent: Agent, client: ProviderClient, context_window: int) -> tuple[Agent, int]:
    """Apply the selected model's listed details to one execution without saving them.

    Profiles keep the user's choices. A fixed cloud context size and the
    inference options a model accepts belong to the model itself.

    Returns:
        The agent with accepted options, thinking and model details, and the
        context window the run uses.
    """
    model_info = await find_model(client, agent.model)
    if model_info is None:
        logger.debug("Model details not found for %s/%s; using profile values", agent.provider, agent.model)
        return agent, context_window

    think = model_info.thinking_required or (agent.think and model_info.supports_thinking)
    if model_info.context_window and (
        "context_window" not in (model_info.inference_controls or ()) or context_window <= 0
    ):
        context_window = model_info.context_window

    return agent.model_copy(update={
        "options": accepted_options(model_info, agent.options, think=think),
        "think": think,
        "model_info": model_info,
    }), context_window
