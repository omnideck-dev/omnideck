"""Filesystem permission policy for the supervisor and broker processes.

Every Python ``chmod`` call inside the supervisor and brokers references the
constants below, never a magic number. ``os.umask(PROCESS_UMASK)`` is set at
the top of each process's ``__main__`` so any file or directory the process
creates without an explicit mode is also owner-only by default.

Runtime sockets (``app.sock`` and per-broker sockets under ``/run/cvault/``)
are readable + writable by the broker UID and the broker GROUP. Computron is
in the broker group purely to connect to these sockets — nothing else.

This module also exposes :func:`disable_core_dumps`, a startup-time
hardening helper for the supervisor and brokers. Core dumps would write
the process's full memory snapshot — credentials included — to disk
where another UID could read it; setting ``RLIMIT_CORE=(0, 0)`` tells
the kernel never to generate one for this process or its children.
"""

from __future__ import annotations

import resource

# Sockets the app server needs to connect to. broker UID owns the file; the
# omnideck UID reaches it via broker-group membership. Other UIDs are blocked
# at the kernel by EACCES before any of our code runs.
SOCKET_MODE = 0o660

# Email-attachment files written by the broker into the shared downloads dir.
# Owner (broker) rw, group (broker — which omnideck is in) r, others none.
# Group read is what lets the omnideck-UID side open these files.
ATTACHMENT_FILE_MODE = 0o640

# Process-wide umask the supervisor and brokers install at startup. ``0o077``
# masks every group/other bit, so any subsequent ``mkdir`` / ``open`` /
# ``write`` produces an owner-only result by default. Explicit chmod calls
# (above) still apply where a specific mode is needed (notably 0o660 sockets,
# which umask cannot widen back open).
PROCESS_UMASK = 0o077


def disable_core_dumps() -> None:
    """Set ``RLIMIT_CORE = (0, 0)`` so the kernel won't dump this process.

    Call once at the top of the supervisor and broker ``__main__`` modules.
    Brokers hold the decrypted credential in memory; a crash with the
    default core-dump policy would write that memory to disk where the
    omnideck UID could read it (the dump file inherits the dumping
    process's UID, but the path and permissions can leak depending on
    ``/proc/sys/kernel/core_pattern``). Hard-capping at zero closes the
    leak path entirely.

    Subprocesses inherit the rlimit, so brokers spawned by the supervisor
    are covered without needing their own call — but each broker calls it
    again anyway for defense in depth and so a broker started outside the
    supervisor (manual debugging, future test harnesses) is also covered.
    """
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
