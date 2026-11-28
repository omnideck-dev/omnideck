"""Entry point for starting the aiohttp chat server."""

from __future__ import annotations

import logging
import os
from functools import partial
from pathlib import Path

import aiohttp.web
from dotenv import load_dotenv

from logging_config import setup_logging
from agents import AgentProfileStore
from brokering import CUSTOM_MCP, SLACK_MCP, STANDARD_INTEGRATIONS, TEST_INTEGRATION, IntegrationCatalogEntry
from artifacts import ArtifactStore
from conversations import ConversationFiles
from integrations import IntegrationService
from providers import ProviderRegistry
from routines import FileRoutineStore, TelegramNotifier
from server import create_app, supervisor_call
from settings import NotificationsConfig, SettingsFile, load_config
from skills import SkillStore

logger = logging.getLogger(__name__)

PORT = int(os.getenv("PORT", "8080"))


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _integration_catalog(external_url: str | None) -> dict[str, IntegrationCatalogEntry]:
    entries = list(STANDARD_INTEGRATIONS)
    if _env_flag("OMNIDECK_ENABLE_TEST_INTEGRATIONS"):
        entries.append(TEST_INTEGRATION)
    if external_url:
        entries += [SLACK_MCP, CUSTOM_MCP]
    return {entry.slug: entry for entry in entries}


def _routine_notifier(config: NotificationsConfig) -> TelegramNotifier | None:
    if not config.enabled:
        return None
    notifier = TelegramNotifier(
        config,
        token=os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        chat_id=os.environ.get("TELEGRAM_CHAT_ID", ""),
    )
    return notifier if notifier.enabled else None


def main() -> None:
    """Create and run the aiohttp application instance.

    Logging and environment variables are initialized here (runtime boundary)
    rather than at import time so that importing this module in tests or other
    tooling does not produce side effects.
    """
    # Initialize environment and logging only when actually running the server.
    load_dotenv()
    setup_logging()
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    external_url = os.environ.get("OMNIDECK_EXTERNAL_URL") or None
    config = load_config()
    home = Path(config.settings.home_dir)
    settings = SettingsFile(home)
    conversation_files = ConversationFiles(home / "conversations")
    app = create_app(
        config=config,
        settings=settings,
        profiles=AgentProfileStore(home / "agent_profiles"),
        skills=SkillStore(home / "skills"),
        conversation_files=conversation_files,
        artifacts=ArtifactStore(home / "artifacts", Path(config.virtual_computer.home_dir)),
        routine_store=FileRoutineStore(
            Path(config.routines.routines_dir or home / "routines"),
            default_timezone=config.routines.timezone,
            delete_history=conversation_files.delete_conversation,
        ),
        providers=ProviderRegistry(
            settings,
            sockets_dir=Path(config.integrations.sockets_dir),
            use_fake=_env_flag("MOCK_LLM"),
        ),
        integrations=IntegrationService(Path(config.integrations.app_sock_path)),
        integration_catalog=_integration_catalog(external_url),
        external_url=external_url,
        ollama_host=os.environ.get("OLLAMA_HOST", "").strip() or None,
        routine_notifier=_routine_notifier(config.routines.notifications),
        supervisor=partial(supervisor_call, app_sock_path=config.integrations.app_sock_path),
    )

    async def _shutdown_executor(_app: aiohttp.web.Application) -> None:  # pragma: no cover
        import asyncio

        loop = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(loop.shutdown_default_executor(), timeout=5.0)
        except asyncio.TimeoutError:
            # Some thread (e.g. a Docker exec stream) is stuck on blocking I/O.
            # Python's _python_exit atexit handler would join it indefinitely, so
            # force-quit now to avoid requiring multiple Ctrl+C presses.
            logger.warning("Executor threads did not finish within 5s; forcing exit")
            os._exit(0)

    app.on_cleanup.append(_shutdown_executor)
    logger.info("Starting server on port %s", PORT)
    from server import SafeAccessLogger
    aiohttp.web.run_app(app, port=PORT, access_log_class=SafeAccessLogger)


if __name__ == "__main__":  # pragma: no cover
    main()
