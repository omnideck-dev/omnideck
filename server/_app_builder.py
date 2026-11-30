"""Builds the whole application from its configuration."""

from __future__ import annotations

from functools import partial
import tempfile
from pathlib import Path

from aiohttp import web

from agent_runtime import AgentFactory, AgentRunner, AgentRuntime, current_conversation_id, publish_current
from agents import AgentProfileStore
from artifacts import ArtifactStore
from browser import BrowserHost, BrowserProfileStore, BrowserRuntime, BrowserSessionPool
from conversations import ConversationFiles, ConversationStore, generate_conversation_title
from goals import GoalRunExtension, GoalStore
from integrations import IntegrationConnectionCache, IntegrationService
from providers import ProviderSource, VisionModel
from routines import FileRoutineStore, TelegramNotifier
from scheduling import Scheduler
from server._aiohttp_app import create_app
from server._brokering import SupervisorCall
from server._integration_catalog import IntegrationCatalog
from settings import AppConfig, SettingsFile
from skills import SkillStore
from tool_catalog import ToolCatalog
from tools import CustomToolRegistry, Desktop, MemoryStore


def build_app(
    config: AppConfig,
    *,
    providers: ProviderSource,
    integrations: IntegrationService,
    supervisor: SupervisorCall,
    integration_catalog: IntegrationCatalog,
    external_url: str | None,
    ollama_host: str | None,
    routine_notifier: TelegramNotifier | None,
) -> web.Application:
    """Build every service from ``config`` and the app that serves them.

    Args:
        config: The application configuration.
        providers: Hands out configured LLM provider clients by name.
        integrations: Lists and invokes the user's connected integrations.
        supervisor: Sends one request to the connection supervisor.
        integration_catalog: The integrations a user can connect.
        external_url: The address the user's browser reaches this app at, or None when there is none.
        ollama_host: The Ollama address the setup wizard offers, or None when there is none.
        routine_notifier: Sends routine run results to the user, or None when notifications are off.

    Returns:
        The configured application.
    """
    home = Path(config.settings.home_dir)
    container_home = Path(config.virtual_computer.home_dir)
    settings = SettingsFile(home)
    profiles = AgentProfileStore(home / "agent_profiles")
    skills = SkillStore(home / "skills")
    conversation_files = ConversationFiles(home / "conversations")
    artifacts = ArtifactStore(home / "artifacts", container_home)
    routine_store = FileRoutineStore(
        Path(config.routines.routines_dir or home / "routines"),
        default_timezone=config.routines.timezone,
        delete_history=conversation_files.delete_conversation,
    )
    goal_store = GoalStore(conversation_files.root)
    integration_cache = IntegrationConnectionCache(integrations)
    browser_runtime = BrowserRuntime(
        BrowserProfileStore(home / "browser" / "profiles"),
        BrowserSessionPool(partial(
            BrowserHost.start, config=config.tools.browser, headless=config.tools.browser.headless,
            downloads_path=str(container_home / "downloads"),
        )),
    )
    memory = MemoryStore(home / "memory.json")
    custom_tools = CustomToolRegistry(
        home / "custom_tools" / "registry.json", container_home / "custom_tools" / "scripts",
    )
    vision = VisionModel(settings, providers.get)
    desktop = Desktop(config.desktop, publish=publish_current, vision=vision)
    catalog = ToolCatalog(
        container_home=container_home, current_browser=browser_runtime.current_browser, browser_config=config.tools.browser,
        fetch_dir=Path("/tmp"), conversations_dir=conversation_files.root,
        conversation_id=current_conversation_id, publish=publish_current, vision=vision, memory=memory,
        custom_tools=custom_tools, routines=routine_store, profiles=profiles,
        custom_tools_enabled=settings.custom_tools_enabled, desktop=desktop if config.features.desktop else None, invoke=integrations.invoke,
    )
    factory = AgentFactory(
        profiles=profiles, skills=skills, tool_categories=catalog.categories, base_tools=catalog.base_tools,
        memory=memory, get_provider=providers.get,
    )
    runner = AgentRunner(
        factory=factory, conversation_files=conversation_files, settings=settings,
        browser_runtime=browser_runtime, container_home=container_home,
        max_parallel_tools=config.parallel.max_concurrent if config.parallel.enabled else 1,
        spill_dir=Path(tempfile.gettempdir()),
    )
    agent_runtime = AgentRuntime(
        runner, resolve_profile=factory.resolve_profile, conversations=ConversationStore(conversation_files),
        artifacts=artifacts, browser_runtime=browser_runtime, integration_cache=integration_cache,
        extensions=[GoalRunExtension(goal_store, enabled=settings.goals_enabled)],
    )
    scheduler = Scheduler(
        limits=config.scheduling.max_concurrent, poll_interval=config.scheduling.poll_interval,
        shutdown_timeout=config.scheduling.shutdown_timeout,
    )
    return create_app(
        config=config,
        agent_runtime=agent_runtime,
        browser_runtime=browser_runtime,
        integration_cache=integration_cache,
        goal_store=goal_store,
        scheduler=scheduler,
        tool_categories=catalog.categories,
        memory=memory,
        custom_tools=custom_tools,
        desktop=desktop,
        routine_store=routine_store,
        settings=settings,
        profiles=profiles,
        skills=skills,
        conversation_files=conversation_files,
        artifacts=artifacts,
        providers=providers,
        integrations=integrations,
        integration_catalog=integration_catalog,
        external_url=external_url,
        ollama_host=ollama_host,
        routine_notifier=routine_notifier,
        supervisor=supervisor,
        generate_title=partial(generate_conversation_title, settings=settings, provider_for=providers.get),
    )
