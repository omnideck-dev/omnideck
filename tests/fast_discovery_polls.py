"""Shrink the pause between integration discovery polls so tests see a poll quickly."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch


@contextmanager
def fast_discovery_polls(factor: float = 500) -> Iterator[None]:
    """Divide asyncio.wait_for timeouts on asyncio.Event waits by ``factor`` while the block runs.

    Discovery sleeps between polls by waiting on its wake event. Other waits keep their real timeouts.
    """
    wait_for = asyncio.wait_for

    def shortened(waited: Any, timeout: float | None) -> Any:
        if timeout is not None and getattr(waited, "__qualname__", "") == "Event.wait":
            timeout = timeout / factor
        return wait_for(waited, timeout)

    with patch("asyncio.wait_for", shortened):
        yield
