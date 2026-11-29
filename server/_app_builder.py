"""Builds the whole application from its configuration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
import tempfile
from pathlib import Path

from aiohttp import web

from agent_runtime import AgentFactory, AgentRunner, AgentRuntime
from agents import AgentProfileStore
from artifacts import ArtifactStore
from browser import BrowserHost, BrowserProfileStore, BrowserRuntime, BrowserSessionPool
from conversations import ConversationFiles, ConversationStore, generate_conversation_title
from events import get_conversation_id, publish_event
from goals import GoalRunExtension, GoalStore
from integrations import IntegrationConnectionCache, IntegrationService
from providers import ProviderSource, VisionModel
from routines import FileRoutineStore, RoutineStore, TelegramNotifier
from scheduling import Scheduler
from server._aiohttp_app import create_app
from server._brokering import SupervisorCall
from server._integration_catalog import IntegrationCatalog
from server._oauth_setup import GOOGLE_AUTH_URI, GOOGLE_TOKEN_URI, MCPOAuthAdapter, OAuthAdapter
from server._ui_routes import UI_DIST_DIR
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
    settings: SettingsFile | None = None,
    profiles: AgentProfileStore | None = None,
    skills: SkillStore | None = None,
    conversation_files: ConversationFiles | None = None,
    artifacts: ArtifactStore | None = None,
    routine_store: RoutineStore | None = None,
    goal_store: GoalStore | None = None,
    integration_cache: IntegrationConnectionCache | None = None,
    browser_runtime: BrowserRuntime | None = None,
    memory: MemoryStore | None = None,
    custom_tools: CustomToolRegistry | None = None,
    agent_runtime: AgentRuntime | None = None,
    scheduler: Scheduler | None = None,
    generate_title: Callable[[str], Awaitable[str]] | None = None,
    mcp_oauth_adapter: Callable[[dict[str, str]], OAuthAdapter] = MCPOAuthAdapter,
    google_auth_uri: str = GOOGLE_AUTH_URI,
    google_token_uri: str = GOOGLE_TOKEN_URI,
    ui_dist_dir: Path = UI_DIST_DIR,
) -> web.Application:
    """Build every service from ``config`` and the app that serves them.

    The provider clients, the integration service and the supervisor are always
    given. Any other service that is given is used as it is, and the rest are
    built from ``config`` on top of the given ones.

    Args:
        config: The application configuration.
        providers: Hands out configured LLM provider clients by name.
        integrations: Lists and invokes the user's connected integrations.
        supervisor: Sends one request to the connection supervisor.
        integration_catalog: The integrations a user can connect.
        external_url: The address the user's browser reaches this app at, or None when there is none.
        ollama_host: The Ollama address the setup wizard offers, or None when there is none.
        routine_notifier: Sends routine run results to the user, or None when notifications are off.
        settings: The user's settings file.
        profiles: The saved agent profiles.
        skills: The saved skill records.
        conversation_files: Every conversation's files.
        artifacts: The index of files agents sent.
        routine_store: Holds routines, their tasks and their runs.
        goal_store: Holds every chat's goals.
        integration_cache: Discovers the connected integrations.
        browser_runtime: Owns the user's and the agents' browsers.
        memory: The agent's saved memories.
        custom_tools: The saved custom tools.
        agent_runtime: Runs agents for chats, goals and routines.
        scheduler: Runs goal and routine work in the background.
        generate_title: Turns a chat's first message into its title.
        mcp_oauth_adapter: Builds the sign-in adapter for an MCP server's settings.
        google_auth_uri: Google's address where the user grants access.
        google_token_uri: Google's address that trades a sign-in code for tokens.
        ui_dist_dir: Folder holding the built browser application.

    Returns:
        The configured application.
    """
    home = Path(config.settings.home_dir)
    container_home = Path(config.virtual_computer.home_dir)
    if settings is None:
        settings = SettingsFile(home)
    if profiles is None:
        profiles = AgentProfileStore(home / "agent_profiles")
    if skills is None:
        skills = SkillStore(home / "skills")
    if conversation_files is None:
        conversation_files = ConversationFiles(home / "conversations")
    if artifacts is None:
        artifacts = ArtifactStore(home / "artifacts", container_home)
    if routine_store is None:
        routine_store = FileRoutineStore(
            Path(config.routines.routines_dir or home / "routines"),
            default_timezone=config.routines.timezone,
            delete_history=conversation_files.delete_conversation,
        )
    if goal_store is None:
        goal_store = GoalStore(conversation_files.root)
    if integration_cache is None:
        integration_cache = IntegrationConnectionCache(integrations)
    if browser_runtime is None:
        browser_runtime = BrowserRuntime(
            BrowserProfileStore(home / "browser" / "profiles"),
            BrowserSessionPool(partial(
                BrowserHost.start, config=config.tools.browser, headless=config.tools.browser.headless,
                downloads_path=str(container_home / "downloads"),
            )),
        )
    if memory is None:
        memory = MemoryStore(home / "memory.json")
    if custom_tools is None:
        custom_tools = CustomToolRegistry(
            home / "custom_tools" / "registry.json", container_home / "custom_tools" / "scripts",
        )
    vision = VisionModel(settings, providers.get)
    desktop = Desktop(config.desktop, publish=publish_event, vision=vision)
    catalog = ToolCatalog(
        container_home=container_home, current_browser=browser_runtime.current_browser, browser_config=config.tools.browser,
        fetch_dir=Path("/tmp"), conversations_dir=conversation_files.root,
        conversation_id=get_conversation_id, publish=publish_event, vision=vision, memory=memory,
        custom_tools=custom_tools, routines=routine_store, profiles=profiles,
        custom_tools_enabled=settings.custom_tools_enabled, desktop=desktop if config.features.desktop else None, invoke=integrations.invoke,
    )
    if agent_runtime is None:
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
    if scheduler is None:
        scheduler = Scheduler(
            limits=config.scheduling.max_concurrent, poll_interval=config.scheduling.poll_interval,
            shutdown_timeout=config.scheduling.shutdown_timeout,
        )
    if generate_title is None:
        generate_title = partial(generate_conversation_title, settings=settings, provider_for=providers.get)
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
        generate_title=generate_title,
        mcp_oauth_adapter=mcp_oauth_adapter,
        google_auth_uri=google_auth_uri,
        google_token_uri=google_token_uri,
        ui_dist_dir=ui_dist_dir,
    )
