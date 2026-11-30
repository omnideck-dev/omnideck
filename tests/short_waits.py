"""Shrink the timeouts asyncio.wait is given, so shutdown deadlines pass quickly."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch


@contextmanager
def short_waits(factor: float = 1000) -> Iterator[None]:
    """Divide every asyncio.wait timeout by ``factor`` while the block runs."""
    wait = asyncio.wait

    def shortened(tasks: Any, *, timeout: float | None = None, **kwargs: Any) -> Any:
        return wait(tasks, timeout=None if timeout is None else timeout / factor, **kwargs)

    with patch("asyncio.wait", shortened):
        yield
