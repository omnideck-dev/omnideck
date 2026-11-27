"""Server-side connection-management client shared by route families."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web

from brokering import call_supervisor
from settings import load_config

SupervisorCall = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


async def supervisor_call(verb: str, args: dict[str, Any]) -> dict[str, Any]:
    """Bound a supervisor call, including credential handoff and cleanup.

    Startup and each credential control exchange may take 30 seconds. Ninety
    seconds leaves room for prepare, activate/discard, and cleanup. Route handlers map
    ``TimeoutError`` (an ``OSError``) to service-unavailable responses.
    """
    # Keep the persisted configuration key stable across the package split.
    app_sock = load_config().integrations.app_sock_path
    return await asyncio.wait_for(
        call_supervisor(verb, args, app_sock_path=app_sock),
        timeout=90.0,
    )


SUPERVISOR_CALL_KEY: web.AppKey[SupervisorCall] = web.AppKey("supervisor_call")
