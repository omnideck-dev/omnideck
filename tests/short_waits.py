"""Shrink the timeouts asyncio waits are given, so shutdown deadlines pass quickly."""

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


@contextmanager
def short_wait_fors(factor: float = 1000) -> Iterator[None]:
    """Divide every asyncio.wait_for timeout by ``factor`` while the block runs."""
    wait_for = asyncio.wait_for

    def shortened(awaitable: Any, timeout: float | None) -> Any:
        return wait_for(awaitable, None if timeout is None else timeout / factor)

    with patch("asyncio.wait_for", shortened):
        yield
