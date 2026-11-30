"""Stores on a temp folder and the runtime pieces built from them."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_runtime import AgentFactory, AgentRunner, AgentRuntime
from agents import AgentProfile, AgentProfileStore
from artifacts import ArtifactStore
from conversations import ConversationFiles, ConversationStore
from settings import SettingsFile
from skills import SkillStore
from providers import FakeProvider
from tools import MemoryStore
from tool_catalog import ToolCategory
from tests.fake_profiles import any_profile
from tests.no_browser import NoBrowser
from tests.no_integrations import no_integrations


@dataclass
class Stores:
    profiles: AgentProfileStore
    skills: SkillStore
    settings: SettingsFile
    files: ConversationFiles
    conversations: ConversationStore
    artifacts: ArtifactStore


def make_stores(root: Path) -> Stores:
    files = ConversationFiles(root / "conversations")
    return Stores(
        profiles=AgentProfileStore(root / "agent_profiles"),
        skills=SkillStore(root / "skills"),
        settings=SettingsFile(root),
        files=files,
        conversations=ConversationStore(files),
        artifacts=ArtifactStore(root / "artifacts", root / "vc"),
    )


def fixed_categories(categories: dict[str, ToolCategory] | None = None) -> Callable[..., Any]:
    async def tool_categories(*_args: Any) -> dict[str, ToolCategory]:
        return dict(categories or {})

    return tool_categories


def make_factory(
    stores: Stores, categories: dict[str, ToolCategory] | None = None, base_tools: Sequence[Callable[..., Any]] = (),
    provider: FakeProvider | None = None,
) -> AgentFactory:
    provider = provider if provider is not None else FakeProvider()
    return AgentFactory(
        profiles=stores.profiles,
        skills=stores.skills,
        tool_categories=fixed_categories(categories),
        base_tools=base_tools,
        memory=MemoryStore(stores.files.root.parent / "memory.json"),
        get_provider=lambda _: provider,
    )


def make_runner(stores: Stores, **kwargs: Any) -> AgentRunner:
    kwargs.setdefault("browser_runtime", NoBrowser())
    kwargs.setdefault("container_home", stores.artifacts.files_root)
    kwargs.setdefault("max_parallel_tools", 1)
    kwargs.setdefault("spill_dir", stores.files.root.parent)
    kwargs.setdefault("factory", make_factory(stores))
    return AgentRunner(
        conversation_files=stores.files,
        settings=stores.settings,
        **kwargs,
    )


def make_runtime(
    runner: Any, stores: Stores, *, resolve_profile: Callable[[str | None], AgentProfile] = any_profile, **kwargs: Any,
) -> AgentRuntime:
    kwargs.setdefault("browser_runtime", NoBrowser())
    kwargs.setdefault("integration_cache", no_integrations())
    return AgentRuntime(
        runner, resolve_profile=resolve_profile, conversations=stores.conversations, artifacts=stores.artifacts,
        **kwargs,
    )
