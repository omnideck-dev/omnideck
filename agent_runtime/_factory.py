"""Translate saved profiles and application services into agent core execution inputs."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any

from agents import AgentProfile, ProfileLookup, make_list_profiles_tool
from agent_core import Agent
from agent_core import AgentCapabilities
from llm import Provider
from providers import VisionModel
from integrations import ConnectionSnapshot
from skills import SkillLookup, is_reserved_skill_id, is_restricted_tool_category, make_list_skills_tool
from tool_catalog import ToolCategory, browser_capability, resolve_skill, resolve_skill_by_name
from tool_schemas import AgentCapability
from tools import load_memory

from ._load_skill import make_load_skill_tool

logger = logging.getLogger(__name__)


class ProfileUnavailableError(ValueError):
    """A run asked for an agent profile that is missing or cannot run."""


def profile_agent_name(profile: AgentProfile) -> str:
    """The name an agent run from this profile goes by."""
    return profile.name.upper()


@dataclass(frozen=True)
class PreparedAgent:
    """Fresh execution inputs; mutable capabilities are never shared across agents."""

    profile: AgentProfile
    agent: Agent
    capabilities: AgentCapabilities
    provider: Provider
    system_prompt: str


class AgentFactory:
    """Own application policy for profile, capability, and prompt composition."""

    def __init__(
        self,
        *,
        profiles: ProfileLookup,
        skills: SkillLookup,
        tool_categories: Callable[[ConnectionSnapshot], Awaitable[Mapping[str, ToolCategory]]],
        get_provider: Callable[[str], Provider],
        vision: VisionModel,
    ) -> None:
        self.profiles = profiles
        self._skills = skills
        self._vision = vision
        self._get_provider = get_provider
        self._tool_categories = tool_categories

    def provider(self, name: str) -> Provider:
        """Return the provider client registered under ``name``."""
        return self._get_provider(name)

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
        agent = self.build_agent(profile, name=name)
        capabilities = await self.build_capabilities(
            profile,
            spawn_agent=spawn_agent,
            restored_skill_ids=restored_skill_ids,
            connections=connections,
        )
        instruction = agent.instruction
        memory = load_memory() if include_memory else {}
        if memory:
            lines = "\n".join(f"  {key}: {entry.value}" for key, entry in memory.items())
            sep = "─" * 64
            instruction = (
                f"\n── Memory (persisted across sessions) ──────────────────────────\n{lines}\n{sep}\n" + instruction
            )
        return PreparedAgent(profile, agent, capabilities, self.provider(agent.provider), instruction)

    async def build_capabilities(
        self,
        profile: AgentProfile,
        *,
        spawn_agent: Callable[..., Any],
        restored_skill_ids: Iterable[str] = (),
        connections: ConnectionSnapshot = (),
    ) -> AgentCapabilities:
        """Build one run's state from agent settings, capabilities, and skills."""
        categories = await self._tool_categories(connections)

        state = AgentCapabilities(
            self._base_tools(
                allow_spawn=profile.allow_spawn,
                spawn_agent=spawn_agent,
                allow_load_skills=profile.allow_load_skills,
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
        self, *, allow_spawn: bool, allow_load_skills: bool, spawn_agent: Callable[..., Any]
    ) -> list[Callable[..., Any]]:
        """Return always-on tools plus the profile's toggle-gated tool pairs."""
        from tools import datetime_tool
        from tools import recall_from_scratchpad, save_to_scratchpad
        from tools import make_describe_image_tool
        from tools import send_file
        from tools import play_audio

        tools: list[Callable[..., Any]] = [
            save_to_scratchpad,
            recall_from_scratchpad,
            send_file,
            play_audio,
            make_describe_image_tool(self._vision),
            datetime_tool,
        ]
        if allow_spawn:
            tools += [spawn_agent, make_list_profiles_tool(self.profiles)]
        if allow_load_skills:
            tools += [make_load_skill_tool(self._skills), make_list_skills_tool(self._skills)]
        return tools

    @staticmethod
    def build_agent(
        profile: AgentProfile,
        *,
        name: str | None = None,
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
            description=profile.description,
            instruction=profile.system_prompt,
            provider=profile.provider,
            model=profile.model,
            think=profile.think or False,
            options=options,
            context_window=profile.context_window or 0,
            compaction_threshold=profile.compaction_threshold or 0.75,
            max_iterations=profile.max_iterations or 0,
        )


