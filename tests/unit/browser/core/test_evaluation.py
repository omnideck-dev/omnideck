"""Cancellation remains bounded even when the renderer stops responding."""

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest
from playwright.async_api import Frame, Page

from browser import Document
from tests.unit.browser.fake_devtools import FakeDevToolsContext, FakeDevToolsSession
from settings import BrowserHumanConfig


class _UnresponsiveSession(FakeDevToolsSession):
    def __init__(self, frame: Any) -> None:
        super().__init__(frame, self._never)
        self.methods: list[str] = []
        self.detach_calls = 0

    @staticmethod
    async def _never(_frame: Any, _expression: str) -> Any:
        await asyncio.Event().wait()

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.methods.append(method)
        if method == "Runtime.releaseObjectGroup":
            await asyncio.Event().wait()
        return await super().send(method, params)

    async def detach(self) -> None:
        self.detach_calls += 1
        await asyncio.Event().wait()


class _UnresponsiveRenderer(FakeDevToolsContext):
    async def new_cdp_session(self, target: Any) -> _UnresponsiveSession:
        session = _UnresponsiveSession(target)
        self.sessions.append(session)
        return session


async def test_cancelled_evaluation_bounds_cleanup_and_detaches():
    frame = MagicMock(spec=Frame)
    renderer = _UnresponsiveRenderer()
    frame.page.context = renderer
    document = Document(frame=frame, page=MagicMock(spec=Page), human=BrowserHumanConfig())

    started = asyncio.get_running_loop().time()
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(document.evaluate("while (true) {}"), timeout=0.02)

    assert asyncio.get_running_loop().time() - started < 1.5
    (session,) = renderer.sessions
    assert session.methods[-2:] == ["Runtime.evaluate", "Runtime.releaseObjectGroup"]
    assert session.detach_calls == 1
