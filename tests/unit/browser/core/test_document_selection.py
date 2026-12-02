"""Tests for selecting the document browser tools should use."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from browser import Browser, Document, Tab
from settings import BrowserToolsConfig, BrowserWaitConfig
from tests.unit.browser.fake_devtools import FakeDevToolsContext
from tests.unit.tools.browser.support.playwright_stubs import EventEmitterStub


ROOT_URL = "https://example.test"


class _FakeFrameElement:
    """Stub for the element returned by frame.frame_element()."""

    def __init__(self, box: dict[str, float] | None) -> None:
        self._box = box

    async def bounding_box(self) -> dict[str, float] | None:
        return self._box


class _FakeFrame:
    """Minimal Frame stub for embedded document selection tests."""

    def __init__(
        self,
        *,
        url: str = "https://iframe.test/widget",
        detached: bool = False,
        box: dict[str, float] | None = None,
        child_count: int = 5,
        cross_origin: bool = False,
    ) -> None:
        self.url = url
        self.page: Any = None
        self.detached = detached
        self._box = box
        self.child_count = child_count
        self._cross_origin = cross_origin
        self._element = _FakeFrameElement(box)

    def is_detached(self) -> bool:
        return self.detached

    async def frame_element(self) -> _FakeFrameElement:
        return self._element

    async def evaluate(self, script: str) -> Any:
        if self._cross_origin:
            raise Exception("Execution context was destroyed")
        if "location.href" in script:
            return self.url
        if "interactive" in script:
            return {
                "children": self.child_count,
                "text": 100 if self.child_count > 0 else 0,
                "interactive": self.child_count,
            }
        return self.child_count


class _FakePage(EventEmitterStub):
    """Minimal Page stub exposing frames and a measurable window size."""

    def __init__(
        self,
        *,
        frames: list[Any] | None = None,
        window: dict[str, int] | None = None,
    ) -> None:
        super().__init__()
        self.frames = frames or []
        # Production runs with no emulated viewport, so viewport_size is None;
        # detection measures the real window via evaluate() instead.
        self.viewport_size = None
        self._window = window or {"width": 1280, "height": 800}
        self.challenge_probes: list[bool] = []
        self.context = FakeDevToolsContext()
        self.main_frame = AsyncMock()
        self.main_frame.page = self
        self.main_frame.evaluate.side_effect = self.evaluate
        for frame in self.frames:
            frame.page = self
        # Prepend main_frame to the frames list so page.frames includes it
        self.frames.insert(0, self.main_frame)
        self.url = ROOT_URL

    async def evaluate(self, script: str) -> Any:
        if "location.href" in script:
            return ROOT_URL
        if "innerWidth" in script:
            return dict(self._window)
        if "challenge-running" in script and self.challenge_probes:
            return self.challenge_probes.pop(0)
        return False

    async def title(self) -> str:
        return "Example"

    def is_closed(self) -> bool:
        return False


class _FakeContext(EventEmitterStub):
    def __init__(self, page: _FakePage) -> None:
        super().__init__()
        self.pages = [page]


def _make_tab(page: _FakePage) -> Tab:
    browser = Browser(_FakeContext(page), config=BrowserToolsConfig())  # type: ignore[arg-type]
    return browser.get_tab(1)


async def _selected_url(tab: Tab) -> str:
    return await (await tab.document()).evaluate("location.href")


def _large_frame(**kwargs: Any) -> _FakeFrame:
    return _FakeFrame(box={"x": 0, "y": 0, "width": 1200, "height": 700}, **kwargs)


def _record_dom_walks(monkeypatch: pytest.MonkeyPatch) -> list[Document]:
    walked: list[Document] = []

    async def evaluate(document: Document, expression: str, arg: Any = None) -> Any:
        walked.append(document)
        return {"nodes": [], "viewport": {}}

    monkeypatch.setattr(Document, "evaluate", evaluate)
    return walked


# ---- embedded document detection ----


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_no_iframes_selects_root() -> None:
    """No iframes on page -> the root document."""
    assert await _selected_url(_make_tab(_FakePage())) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_large_iframe_selects_frame() -> None:
    """An iframe covering >25% of viewport is selected."""
    frame = _FakeFrame(box={"x": 0, "y": 0, "width": 1000, "height": 700})
    page = _FakePage(frames=[frame])
    assert await _selected_url(_make_tab(page)) == frame.url


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_small_iframe_ignored() -> None:
    """An iframe smaller than 25% of viewport is ignored."""
    # Viewport is 1280x800 = 1_024_000.  25% = 256_000.
    # This frame is 200x200 = 40_000 — well below threshold.
    frame = _FakeFrame(box={"x": 10, "y": 10, "width": 200, "height": 200})
    page = _FakePage(frames=[frame])
    assert await _selected_url(_make_tab(page)) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_cross_origin_iframe_skipped() -> None:
    """Cross-origin iframe (evaluate throws) is skipped."""
    page = _FakePage(frames=[_large_frame(cross_origin=True)])
    assert await _selected_url(_make_tab(page)) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_detached_iframe_skipped() -> None:
    """Detached iframe is skipped."""
    page = _FakePage(frames=[_large_frame(detached=True)])
    assert await _selected_url(_make_tab(page)) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_empty_iframe_skipped() -> None:
    """Iframe with no children is skipped."""
    page = _FakePage(frames=[_large_frame(child_count=0)])
    assert await _selected_url(_make_tab(page)) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_detect_picks_largest_frame() -> None:
    """When multiple qualifying frames exist, the largest wins."""
    small = _FakeFrame(
        url="https://small.test",
        box={"x": 0, "y": 0, "width": 700, "height": 500},
    )
    large = _FakeFrame(
        url="https://large.test",
        box={"x": 0, "y": 0, "width": 1200, "height": 750},
    )
    page = _FakePage(frames=[small, large])
    assert await _selected_url(_make_tab(page)) == large.url


# ---- document selection tests ----


@pytest.mark.unit
@pytest.mark.asyncio
async def test_document_selects_cached_embedded_content() -> None:
    """A selected embedded content frame stays selected while it is cached."""
    frame = _large_frame()
    tab = _make_tab(_FakePage(frames=[frame]))
    assert await _selected_url(tab) == frame.url
    frame.child_count = 0
    assert await _selected_url(tab) == frame.url


@pytest.mark.unit
@pytest.mark.asyncio
async def test_document_falls_back_to_root_on_detach() -> None:
    """When the cached frame detaches, drop it and fall back to the page."""
    frame = _large_frame()
    tab = _make_tab(_FakePage(frames=[frame]))
    assert await _selected_url(tab) == frame.url
    frame.detached = True
    assert await _selected_url(tab) == ROOT_URL
    assert await _selected_url(tab) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_navigation_leaves_other_tabs_documents_untouched() -> None:
    """Navigating one tab leaves another tab's document untouched."""
    frame = _large_frame()
    other_frame = _large_frame()
    page = _FakePage(frames=[frame])
    tab = _make_tab(page)
    other_tab = _make_tab(_FakePage(frames=[other_frame]))
    assert await _selected_url(tab) == frame.url
    assert await _selected_url(other_tab) == other_frame.url
    frame.child_count = 0
    other_frame.child_count = 0

    page.emit("framenavigated", page.main_frame)

    assert await _selected_url(tab) == ROOT_URL
    assert await _selected_url(other_tab) == other_frame.url


@pytest.mark.unit
@pytest.mark.asyncio
async def test_main_document_navigation_invalidates_selected_document() -> None:
    frame = _large_frame()
    page = _FakePage(frames=[frame])
    tab = _make_tab(page)
    assert await _selected_url(tab) == frame.url
    frame.child_count = 0

    page.emit("framenavigated", page.main_frame)

    assert await _selected_url(tab) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_only_selected_document_navigation_invalidates_selection() -> None:
    selected = _large_frame()
    page = _FakePage(frames=[selected])
    tab = _make_tab(page)
    assert await _selected_url(tab) == selected.url
    selected.child_count = 0

    page.emit("framenavigated", _FakeFrame())
    assert await _selected_url(tab) == selected.url

    page.emit("framenavigated", selected)
    assert await _selected_url(tab) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
async def test_unmeasurable_window_selects_root() -> None:
    """When the window size can't be measured (zero-sized), the root document is selected."""
    page = _FakePage(frames=[_large_frame()], window={"width": 0, "height": 0})
    assert await _selected_url(_make_tab(page)) == ROOT_URL


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("has_loaded_content", [True, False])
async def test_render_reselects_loaded_frame_without_replacing_unchanged_root(
    monkeypatch: pytest.MonkeyPatch,
    has_loaded_content: bool,
) -> None:
    frame = _large_frame(child_count=0)
    tab = _make_tab(_FakePage(frames=[frame]))
    root = await tab.document()
    settled: list[Document] = []

    async def settle(document: Document, waits: BrowserWaitConfig) -> Any:
        settled.append(document)
        frame.child_count = 5 if has_loaded_content else 0
        return SimpleNamespace(error=None)

    monkeypatch.setattr(Document, "settle", settle)
    walked = _record_dom_walks(monkeypatch)
    await tab.render_document()

    current = await tab.document()
    if has_loaded_content:
        assert current is not root
        assert settled == [root, current]
    else:
        assert current is root
        assert settled == [root]
    assert walked == [current]
    monkeypatch.undo()
    assert await _selected_url(tab) == (frame.url if has_loaded_content else ROOT_URL)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_render_reselection_keeps_challenge_ahead_of_loaded_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    frame = _large_frame(child_count=0)
    page = _FakePage(frames=[frame])
    page.challenge_probes = [False, True, True]
    tab = _make_tab(page)

    async def settle(document: Document, waits: BrowserWaitConfig) -> Any:
        frame.child_count = 5
        return SimpleNamespace(error=None)

    monkeypatch.setattr(Document, "settle", settle)
    walked = _record_dom_walks(monkeypatch)
    rendered = await tab.render_document()

    assert tab.challenge is not None
    assert tab.challenge.vendor == "cloudflare"
    assert walked == []
    assert rendered.content == tab.challenge.banner
    assert rendered.settle_timings is None
    monkeypatch.undo()
    assert await _selected_url(tab) == ROOT_URL
