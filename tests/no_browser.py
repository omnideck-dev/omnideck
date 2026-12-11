"""A browser runtime for runs that never open a browser."""

from contextlib import asynccontextmanager


class NoBrowser:
    """Gives every execution no browser and closes nothing."""

    def __init__(self) -> None:
        self.closed = False

    @asynccontextmanager
    async def execution(self, **_kwargs):
        yield

    async def close(self) -> None:
        self.closed = True
