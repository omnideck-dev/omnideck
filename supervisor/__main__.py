"""``python -m supervisor`` entry point.

Starts the :class:`Supervisor` and blocks until SIGTERM or SIGINT. Paths default
to the container-native layout and can be overridden via env vars for local
development or alternative deployments.

Env overrides (all optional)::

    SUPERVISOR_VAULT_DIR        default /var/lib/omnideck/vault      (persistent)
    SUPERVISOR_APP_SOCK         default /run/cvault/app.sock         (tmpfs)
    SUPERVISOR_SOCKETS_DIR      default /run/cvault                  (tmpfs)
    SUPERVISOR_DOWNLOADS_DIR    default /home/omnideck/downloads     (downloads)

The downloads dir is the shared "downloads" host-path role — agent-initiated
retrievals (browser saves, email attachments) land here. It's threaded into
the supervisor as a :class:`HostPath` registry entry, not a hardcoded
parameter, so future broker kinds that want their own shared dirs can opt
in via the catalog without touching this entry point.

Exit codes: 0 on clean shutdown, 1 on startup failure.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from brokering import (
    CUSTOM_MCP,
    PROCESS_UMASK,
    SLACK_MCP,
    STANDARD_INTEGRATIONS,
    TEST_INTEGRATION,
    CatalogEntry,
    disable_core_dumps,
    model_provider_catalog,
)
from supervisor._lifecycle import Supervisor
from supervisor._types import HostPath

# Owner-only by default for everything this process creates. Specific call
# sites still set explicit modes (e.g. 0o660 sockets), but anything created
# without an explicit mode lands at 0o700 / 0o600 — see brokering/_perms.py.
os.umask(PROCESS_UMASK)

# No core dumps — the supervisor holds the master key in memory while
# decrypt operations are in flight, and the rlimit is inherited by every
# broker it spawns. A kernel-generated core would write that memory to
# disk where the omnideck UID could read it.
disable_core_dumps()

logger = logging.getLogger("supervisor")

_DEFAULT_VAULT_DIR = "/var/lib/omnideck/vault"
_DEFAULT_APP_SOCK = "/run/cvault/app.sock"
_DEFAULT_SOCKETS_DIR = "/run/cvault"
_DEFAULT_DOWNLOADS_DIR = "/home/omnideck/downloads"


def _build_host_paths() -> dict[str, HostPath]:
    """Construct the production host-path registry from defaults + env overrides."""
    downloads_dir = Path(
        os.environ.get("SUPERVISOR_DOWNLOADS_DIR", _DEFAULT_DOWNLOADS_DIR),
    )
    return {
        "downloads": HostPath(
            path=downloads_dir,
            description="agent-retrieved files (browser saves, email attachments)",
            owner="omnideck",
            group="broker",
            mode=0o3770,
        ),
    }


def _build_catalog() -> dict[str, CatalogEntry]:
    entries = list(STANDARD_INTEGRATIONS)
    if os.environ.get("OMNIDECK_ENABLE_TEST_INTEGRATIONS", "").strip().lower() in {"1", "true", "yes", "on"}:
        entries.append(TEST_INTEGRATION)
    if os.environ.get("OMNIDECK_EXTERNAL_URL"):
        entries += [SLACK_MCP, CUSTOM_MCP]
    return {**{entry.slug: entry for entry in entries}, **model_provider_catalog()}


async def _run() -> int:
    vault_dir = Path(os.environ.get("SUPERVISOR_VAULT_DIR", _DEFAULT_VAULT_DIR))
    app_sock_path = Path(os.environ.get("SUPERVISOR_APP_SOCK", _DEFAULT_APP_SOCK))
    sockets_dir = Path(os.environ.get("SUPERVISOR_SOCKETS_DIR", _DEFAULT_SOCKETS_DIR))

    sup = Supervisor(
        vault_dir=vault_dir,
        app_sock_path=app_sock_path,
        sockets_dir=sockets_dir,
        host_paths=_build_host_paths(),
        catalog=_build_catalog(),
    )
    await sup.start()

    # Block until SIGTERM / SIGINT; asyncio's signal handler just sets an event.
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    try:
        await stop.wait()
    finally:
        await sup.stop()
    return 0


def main() -> None:
    """Configure logging, run the async body, exit with its return code."""
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.INFO,
        format="[%(name)s] %(asctime)s %(levelname)s %(message)s",
    )
    try:
        code = asyncio.run(_run())
    except KeyboardInterrupt:
        code = 0
    sys.exit(code)


if __name__ == "__main__":
    main()
