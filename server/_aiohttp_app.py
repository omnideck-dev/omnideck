# Standard library imports
"""aiohttp web server exposing the COMPUTRON_9000 agent API.

This module now exposes a create_app() factory instead of instantiating the
application at import time. It also separates route handlers, uses Pydantic
models for structured validation, centralizes streaming logic, and configures
static file serving through aiohttp's built-in static route helpers.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from aiohttp import web
from pydantic import ValidationError

if TYPE_CHECKING:  # pragma: no cover - typing only
    from collections.abc import Awaitable, Callable

    from aiohttp.web_request import Request
    from aiohttp.web_response import StreamResponse

    from browser import BrowserRuntime
    from goals import GoalStore
    from integrations import IntegrationConnectionCache, IntegrationService
    from routines import RoutineStore, TelegramNotifier

from functools import partial

from agent_runtime import AgentFactory, AgentRunner, AgentRuntime
from agents import AgentProfileStore
from artifacts import ArtifactStore
from settings import AppConfig, RoutinesConfig, SettingsFile
from conversations import ConversationFiles, ConversationStore, generate_conversation_title
from skills import SkillStore
from tool_catalog import tool_categories
from providers import ProviderSource, VisionModel
from server._provider_lookup import PROVIDERS_KEY
from scheduling import Scheduler
from server._brokering import SupervisorCall
from server._integration_catalog import IntegrationCatalog
from server._scheduling import SCHEDULER_KEY
from server._agent_run_routes import register_agent_run_routes
from server._agent_runtime import AGENT_RUNTIME_KEY
from server._artifacts_routes import register_artifacts_routes
from server._browser_control_routes import register_browser_control_routes
from server._browser_profile_routes import register_browser_profile_routes
from server._container_file_routes import register_container_file_routes
from server._conversation_activity import ConversationActivityFeed
from server._conversation_routes import register_conversation_routes
from server._custom_app_routes import register_custom_app_routes
from server._custom_tool_routes import register_custom_tool_routes
from server._desktop_routes import register_desktop_routes
from server._feature_routes import register_feature_routes
from server._goal_routes import register_goal_routes
from server._goals import create_goal_store, setup_goals, start_goals
from server._run_activity import ACTIVITY_FEEDS_KEY
from server._oauth_setup import GOOGLE_AUTH_URI, GOOGLE_TOKEN_URI, MCPOAuthAdapter, OAuthAdapter, register_oauth_routes
from server._integrations_routes import register_integrations_routes
from server._memory_routes import register_memory_routes
from server._model_routes import register_model_routes
from server._pack_routes import register_pack_routes
from server._profile_routes import register_profile_routes
from server._provider_routes import register_provider_routes
from server._settings_routes import register_settings_routes
from server._setup import is_ready as is_setup_ready
from server._setup_routes import register_setup_routes
from server._skill_routes import register_skill_routes
from server._task_routes import ROUTINE_SERVICE_KEY, register_task_routes
from server._tool_category_routes import register_tool_category_routes
from server._ui_routes import UI_DIST_DIR, register_ui_routes
from server._stores import (
    ARTIFACTS_KEY, CONVERSATION_FILES_KEY, PROFILES_KEY, ROUTINE_STORE_KEY, SETTINGS_KEY, SKILLS_KEY,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "POST, PUT, PATCH, OPTIONS, GET, DELETE",
    # X-Requested-With is intentionally NOT listed here — cross-origin requests
    # cannot set it (browser blocks them at preflight), so its presence signals
    # that a request is same-origin. This is a lightweight CSRF guard.
    "Access-Control-Allow-Headers": "Content-Type",
}

_CSRF_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@web.middleware
async def cors_and_error_middleware(
    request: Request, handler: Callable[[Request], Awaitable[StreamResponse]]
) -> StreamResponse:
    """Add CORS headers, enforce CSRF check, and convert validation errors to JSON."""
    if request.method == "OPTIONS":
        return web.Response(status=200, headers=_CORS_HEADERS)
    # CSRF: mutating requests must carry X-Requested-With: XMLHttpRequest.
    # Same-origin JS can always set this header; cross-origin JS cannot because
    # the server does not list it in Access-Control-Allow-Headers.
    if request.method in _CSRF_METHODS and request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return web.json_response({"error": "CSRF check failed"}, status=403, headers=_CORS_HEADERS)
    try:
        resp: StreamResponse = await handler(request)
    except ValidationError as exc:  # pragma: no cover - handled uniformly
        logger.warning("Validation error: %s", exc)
        return web.json_response({"error": "Invalid request"}, status=400, headers=_CORS_HEADERS)
    if isinstance(resp, web.StreamResponse):
        for k, v in _CORS_HEADERS.items():
            resp.headers.setdefault(k, v)
    return resp


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------


def create_app(
    *,
    config: AppConfig,
    client_max_size: int = 50 * 1024**2,
    agent_runtime: AgentRuntime | None = None,
    browser_runtime: BrowserRuntime | None = None,
    integration_cache: IntegrationConnectionCache | None = None,
    goal_store: GoalStore | None = None,
    scheduler: Scheduler | None = None,
    routine_store: RoutineStore,
    settings: SettingsFile,
    profiles: AgentProfileStore,
    skills: SkillStore,
    conversation_files: ConversationFiles,
    artifacts: ArtifactStore,
    providers: ProviderSource,
    integrations: IntegrationService,
    integration_catalog: IntegrationCatalog,
    external_url: str | None,
    ollama_host: str | None,
    routine_notifier: TelegramNotifier | None,
    supervisor: SupervisorCall,
    generate_title: Callable[[str], Awaitable[str]] | None = None,
    mcp_oauth_adapter: Callable[[dict[str, str]], OAuthAdapter] = MCPOAuthAdapter,
    google_auth_uri: str = GOOGLE_AUTH_URI,
    google_token_uri: str = GOOGLE_TOKEN_URI,
    ui_dist_dir: Path = UI_DIST_DIR,
) -> web.Application:
    """Create and configure the aiohttp application.

    The config, the stores, the provider registry, the integration service, the
    integration catalog, the supervisor client and the environment values are required. Every other service
    argument left as ``None`` is built here, and every function argument
    defaults to the real one.

    Args:
        config: The application configuration.
        client_max_size: Maximum allowed request body size in bytes.
        agent_runtime: Runs agents for chats, goals and routines.
        browser_runtime: Owns the user's and the agents' browsers.
        integration_cache: Discovers the connected integrations.
        goal_store: Holds every chat's goals.
        scheduler: Runs goal and routine work in the background.
        routine_store: Holds routines, their tasks and their runs.
        settings: The user's settings file.
        profiles: The saved agent profiles.
        skills: The saved skill records.
        conversation_files: Every conversation's files.
        artifacts: The index of files agents sent.
        providers: Hands out configured LLM provider clients by name.
        integrations: Lists and invokes the user's connected integrations.
        integration_catalog: The integrations a user can connect.
        external_url: The address the user's browser reaches this app at, or None when there is none.
        ollama_host: The Ollama address the setup wizard offers, or None when there is none.
        routine_notifier: Sends routine run results to the user, or None when notifications are off.
        supervisor: Sends one request to the connection supervisor.
        generate_title: Turns a chat's first message into its title.
        mcp_oauth_adapter: Builds the sign-in adapter for an MCP server's settings.
        google_auth_uri: Google's address where the user grants access.
        google_token_uri: Google's address that trades a sign-in code for tokens.
        ui_dist_dir: Folder holding the built browser application.

    Returns:
        Configured aiohttp web.Application instance.
    """
    from browser import BrowserProfileStore, BrowserRuntime
    from server._browser_runtime import BROWSER_RUNTIME_KEY
    from integrations import IntegrationConnectionCache
    from server._integration_cache import INTEGRATION_CACHE_KEY
    from server._integration_selections import SELECTION_MUTATION_LOCK

    vision = VisionModel(settings, providers.get)
    if generate_title is None:
        generate_title = partial(generate_conversation_title, settings=settings, provider_for=providers.get)
    categories = partial(
        tool_categories, routines=routine_store, profiles=profiles,
        custom_tools_enabled=settings.custom_tools_enabled, vision=vision, invoke=integrations.invoke,
    )
    if browser_runtime is None:
        browser_runtime = BrowserRuntime(BrowserProfileStore(Path(config.settings.home_dir) / "browser" / "profiles"))
    app = web.Application(client_max_size=client_max_size, middlewares=[cors_and_error_middleware])
    app[SETTINGS_KEY] = settings
    app[PROFILES_KEY] = profiles
    app[SKILLS_KEY] = skills
    app[CONVERSATION_FILES_KEY] = conversation_files
    app[ARTIFACTS_KEY] = artifacts
    app[ROUTINE_STORE_KEY] = routine_store
    app[PROVIDERS_KEY] = providers
    app[BROWSER_RUNTIME_KEY] = browser_runtime
    if integration_cache is None:
        integration_cache = IntegrationConnectionCache(integrations)
    app[INTEGRATION_CACHE_KEY] = integration_cache
    app[ACTIVITY_FEEDS_KEY] = [ConversationActivityFeed(conversation_files)]
    goal_extension = create_goal_store(app, goal_store)
    app[SELECTION_MUTATION_LOCK] = asyncio.Lock()
    if agent_runtime is None:
        factory = AgentFactory(
            profiles=profiles, skills=skills, tool_categories=categories, get_provider=providers.get, vision=vision,
        )
        runner = AgentRunner(
            factory=factory, conversation_files=conversation_files, settings=settings, browser_runtime=browser_runtime,
            container_home=Path(config.virtual_computer.home_dir),
            max_parallel_tools=config.parallel.max_concurrent if config.parallel.enabled else 1,
        )
        agent_runtime = AgentRuntime(
            runner, resolve_profile=factory.resolve_profile, conversations=ConversationStore(conversation_files), artifacts=artifacts,
            browser_runtime=browser_runtime, integration_cache=integration_cache, extensions=[goal_extension],
        )
    app[AGENT_RUNTIME_KEY] = agent_runtime
    if scheduler is None:
        scheduling = config.scheduling
        scheduler = Scheduler(
            limits=scheduling.max_concurrent, poll_interval=scheduling.poll_interval,
            shutdown_timeout=scheduling.shutdown_timeout,
        )
    app[SCHEDULER_KEY] = scheduler
    setup_goals(app, app[SCHEDULER_KEY])

    # Agent-run HTTP channel adapter
    register_agent_run_routes(app)

    # Custom tools and memory
    register_custom_tool_routes(app)
    register_memory_routes(app)

    # Feature flags
    register_feature_routes(app, desktop_enabled=config.features.desktop)

    # Experimental Custom Apps
    register_custom_app_routes(app, apps_root=Path(config.virtual_computer.home_dir) / "apps")

    # Models + agents + providers
    register_model_routes(app)
    register_provider_routes(app, supervisor=supervisor)

    # Agent profiles
    register_profile_routes(app, supervisor=supervisor)

    # Editable skills
    register_skill_routes(app, supervisor=supervisor)

    # Sharing: export/import for profiles and skills
    register_pack_routes(app)

    # Tool-category catalog
    register_tool_category_routes(app, categories=categories)

    # Application settings
    register_settings_routes(app)

    # Setup wizard completion
    register_setup_routes(app, ollama_host=ollama_host)

    # Desktop API
    register_desktop_routes(app)

    # Browser takeover side channel (WebSocket)
    register_browser_control_routes(app)
    register_browser_profile_routes(app)

    # Conversation sessions API
    register_conversation_routes(app, generate_title=generate_title)
    register_goal_routes(app)

    # Artifacts hub API
    register_artifacts_routes(app)

    # Task engine routes
    register_task_routes(app)

    # Integrations (supervisor / brokers)
    register_integrations_routes(app, supervisor=supervisor, catalog=integration_catalog)
    register_oauth_routes(
        app, supervisor=supervisor, mcp_adapter=mcp_oauth_adapter, catalog=integration_catalog,
        external_url=external_url, google_auth_uri=google_auth_uri, google_token_uri=google_token_uri,
    )

    # Container file serving — lets the frontend (and agent-authored HTML) reference
    # container files by their real path instead of base64-encoding them.
    register_container_file_routes(app, home=Path(config.virtual_computer.home_dir))

    # UI routes
    register_ui_routes(app, dist_dir=ui_dist_dir, custom_css=Path(config.settings.home_dir) / "custom.css")

    # Phase 1: Configure services. Data migrations already completed in bootstrap.
    app.on_startup.append(partial(
        _configure_routines, routines=config.routines,
        max_concurrent=config.scheduling.max_concurrent["routines"], notifier=routine_notifier,
    ))

    # Phase 2: Readiness signals — each contributor hook calls
    # ``register_ready_contributor`` and signals its event when its
    # prerequisite is met. ``_init_ready_signal`` aggregates them all into
    # ``app["ready"]``; it MUST run after every contributor hook so the
    # contributor list is fully populated before the aggregator inspects it.
    # Adding a new gating signal: a new ``_init_*_signal`` hook above the
    # aggregator. The deferred init in Phase 3 stays unchanged.
    #   * setup readiness — fires when the setup wizard completes (or
    #     immediately if it already did on a previous boot).
    #   * integrations readiness — fires when the supervisor cache load
    #     finishes, which transitively means every registered broker has
    #     completed its READY handshake.
    app.on_startup.append(_init_setup_signal)
    app.on_startup.append(_init_integrations_signal)
    app.on_startup.append(_init_ready_signal)

    # Phase 3: Deferred subsystems — a single background task awaits
    # ``app["ready"]`` and then initializes everything that needed to wait.
    app.on_startup.append(_start_deferred_subsystems)
    app.on_cleanup.append(_stop_deferred_subsystems)
    app.on_cleanup.append(_stop_active_run_manager)
    app.on_cleanup.append(_stop_integrations)

    return app


async def _stop_active_run_manager(app: web.Application) -> None:
    """Gracefully stop process-owned agent runs during server shutdown."""
    await app[AGENT_RUNTIME_KEY].close()


def register_ready_contributor(app: web.Application, name: str) -> asyncio.Event:
    """Register a contributor to the aggregate ``app["ready"]`` event.

    Returns the ``asyncio.Event`` the caller signals when its prerequisite
    is met. ``_init_ready_signal`` collects every registered contributor and
    sets ``app["ready"]`` once they're all signalled.

    Must be called from an on-startup hook registered before
    ``_init_ready_signal`` so the aggregator sees the contributor.
    """
    event = asyncio.Event()
    app.setdefault("_ready_contributors", []).append((name, event))
    return event


async def _init_setup_signal(app: web.Application) -> None:
    """Register the setup-readiness contributor."""
    app["setup_ready"] = register_ready_contributor(app, "setup")
    if is_setup_ready(app[SETTINGS_KEY]):
        app["setup_ready"].set()
        logger.info("Setup already complete — setup-ready signal set")
    else:
        logger.info("Setup not complete — waiting for wizard to finish")


_INTEGRATIONS_LOAD_DEADLINE_SECONDS = 30.0


async def _init_integrations_signal(app: web.Application) -> None:
    """Start discovery polling and register its bounded initial-readiness gate.

    The supervisor binds ``app.sock`` after reconciling stored brokers
    (an upstream IMAP/CalDAV login per integration), which can take a
    couple of seconds during a cold container start. We retry the cache
    load until it succeeds or a generous deadline elapses, so the chat
    agent's first turn finds the cache already warm. If the deadline
    fires (supervisor permanently unreachable), the readiness event
    still fires so deferred subsystems aren't held up forever — chat
    keeps working without integration tools and the UI surfaces the
    "Integrations unavailable" state.
    """
    from server._integration_cache import INTEGRATION_CACHE_KEY

    app["integrations_ready"] = register_ready_contributor(app, "integrations")
    cache = app[INTEGRATION_CACHE_KEY]
    cache.start()

    async def _wait_for_initial_snapshot() -> None:
        try:
            await asyncio.wait_for(cache.wait_loaded(), _INTEGRATIONS_LOAD_DEADLINE_SECONDS)
            logger.info("Integrations cache loaded")
        except TimeoutError:
            logger.warning("Starting without integrations; discovery will keep retrying")
        finally:
            app["integrations_ready"].set()

    # Store the task on the app so the GC doesn't drop it before it completes.
    app["_integrations_load"] = asyncio.create_task(
        _wait_for_initial_snapshot(),
        name="integrations-load-gate",
    )


async def _stop_integrations(app: web.Application) -> None:
    """Stop startup waiters and the application-owned discovery poller."""
    from server._integration_cache import INTEGRATION_CACHE_KEY

    tasks = [app.get("_integrations_load"), app.get("_ready_watcher")]
    for task in tasks:
        if task is not None:
            task.cancel()
    await asyncio.gather(*(task for task in tasks if task is not None), return_exceptions=True)
    await app[INTEGRATION_CACHE_KEY].close()


async def _init_ready_signal(app: web.Application) -> None:
    """Aggregate every registered contributor into ``app["ready"]``.

    Spawns a watcher task that awaits each contributor's event in turn and
    sets ``app["ready"]`` once they're all signalled. Runs after every
    ``_init_*_signal`` hook so the contributor list is complete.
    """
    app["ready"] = asyncio.Event()
    contributors = app.get("_ready_contributors", [])
    if not contributors:
        app["ready"].set()
        return

    async def _watch() -> None:
        for name, event in contributors:
            if not event.is_set():
                logger.info("Waiting on readiness signal: %s", name)
            await event.wait()
        app["ready"].set()
        logger.info("All readiness signals set")

    app["_ready_watcher"] = asyncio.create_task(_watch(), name="ready-watcher")


async def _start_deferred_subsystems(app: web.Application) -> None:
    """Wait for ``app["ready"]``, then initialize all deferred subsystems."""

    async def _deferred() -> None:
        try:
            if not app["ready"].is_set():
                logger.info("Deferred subsystems waiting for readiness")
            await app["ready"].wait()
            logger.info("Ready — starting deferred subsystems")
            await start_goals(app)
            await app[SCHEDULER_KEY].start()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Failed to start deferred subsystems")

    app["_deferred_init"] = asyncio.create_task(_deferred(), name="deferred-init")


async def _configure_routines(
    app: web.Application, *, routines: RoutinesConfig, max_concurrent: int, notifier: TelegramNotifier | None,
) -> None:
    """Compose routine services before requests; defer execution until readiness."""
    from routine_runner import TaskExecutor
    from routines import RoutineService, RoutineWorkSource

    store = app[ROUTINE_STORE_KEY]
    if not routines.enabled:
        app[ROUTINE_SERVICE_KEY] = RoutineService(store, runner=None)
        return

    executor = TaskExecutor(store, app[AGENT_RUNTIME_KEY], app[PROFILES_KEY])
    runner = RoutineWorkSource(store, executor, routines, max_concurrent=max_concurrent, notifier=notifier)
    app[SCHEDULER_KEY].register(runner)
    app["routine_work_source"] = runner
    app[ROUTINE_SERVICE_KEY] = RoutineService(store, runner)


async def _stop_deferred_subsystems(app: web.Application) -> None:
    """Cancel the deferred init task and stop all subsystems."""
    init_task = app.get("_deferred_init")
    if init_task and not init_task.done():
        init_task.cancel()
    if init_task is not None:
        await asyncio.gather(init_task, return_exceptions=True)
    await app[SCHEDULER_KEY].stop()


__all__ = ["AGENT_RUNTIME_KEY", "create_app"]
