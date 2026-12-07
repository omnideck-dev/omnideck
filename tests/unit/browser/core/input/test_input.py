"""Physical input routed through ``Document``.

Playwright pages, frames, and locators are stubbed so each test can record the
mouse and keyboard calls a document issues. Randomized human timing is pinned
to zero through the standard ``random`` module so tests run instantly.
"""

from __future__ import annotations

import random
from typing import cast

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Page

from browser import BrowserToolError, Document, ResolvedElement
from settings import BrowserHumanConfig


class DummyMouse:
    def __init__(self, recorder: list[str]):
        self.recorder = recorder

    async def move(self, x, y, steps=1):
        self.recorder.append(f"move:{x:.1f}:{y:.1f}:{steps}")

    async def down(self):
        self.recorder.append("down")

    async def up(self):
        self.recorder.append("up")


class DummyKeyboard:
    def __init__(self, recorder: list[str]):
        self.recorder = recorder

    async def press(self, key: str, delay: int = 0):
        self.recorder.append(f"press:{key}:{delay}")

    async def type(self, ch: str):
        self.recorder.append(f"type:{ch}")

    async def down(self, key: str):
        self.recorder.append(f"down:{key}")

    async def up(self, key: str):
        self.recorder.append(f"up:{key}")


class DummyElementHandle:
    def __init__(self, bounding_box=None):
        self._box = bounding_box

    async def bounding_box(self):
        return self._box

    async def get_attribute(self, name):
        return None


class DummyLocator:
    def __init__(self, handle: DummyElementHandle | None):
        self.handle = handle
        self.first = self

    async def count(self) -> int:
        return 1

    async def element_handle(self, timeout: int | None = None):
        return self.handle


class DummyContext:
    def __init__(self):
        self.cdp_targets: list[object] = []

    async def new_cdp_session(self, target):
        self.cdp_targets.append(target)
        raise PlaywrightError("DevTools is unavailable in this test")


class DummyFrame:
    def __init__(self, page):
        self.page = page
        self.parent_frame = None

    def locator(self, selector: str) -> DummyLocator:
        ref = selector.removeprefix('[data-ct-ref="').removesuffix('"]')
        return DummyLocator(self.page.handles[ref])


class DummyPage:
    def __init__(self, mouse=None, keyboard=None):
        self.mouse = mouse
        self.keyboard = keyboard
        self.context = DummyContext()
        self.handles: dict[str, DummyElementHandle | None] = {}
        self.main_frame = DummyFrame(page=self)


@pytest.fixture(autouse=True)
def instant_human_timing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(random, "randint", lambda a, b: 0)
    monkeypatch.setattr(random, "uniform", lambda a, b: 0.0)
    monkeypatch.setattr(random, "random", lambda: 0.5)


def _document(page: DummyPage, frame: DummyFrame | None = None) -> Document:
    return Document(frame=cast(Frame, frame or DummyFrame(page=page)), page=cast(Page, page), human=BrowserHumanConfig())


async def _element(document: Document, page: DummyPage, box: dict | None, ref: str = "1") -> ResolvedElement:
    page.handles[ref] = DummyElementHandle(bounding_box=box) if box is not None else None
    return await document.resolve_ref(ref, tool_name="test")


@pytest.mark.unit
async def test_click_moves_to_element_center_then_presses() -> None:
    recorder: list[str] = []
    page = DummyPage(mouse=DummyMouse(recorder))
    frame = DummyFrame(page=page)
    document = _document(page, frame)

    await document.click(await _element(document, page, {"x": 10.0, "y": 20.0, "width": 100.0, "height": 40.0}))

    assert page.context.cdp_targets == [page.main_frame]
    moves = [entry for entry in recorder if entry.startswith("move:")]
    assert moves
    assert moves[-1] == "move:60.0:40.0:1"
    assert recorder[-2:] == ["down", "up"]


@pytest.mark.unit
async def test_click_rejects_stale_element_before_pointer_input() -> None:
    recorder: list[str] = []
    page = DummyPage(mouse=DummyMouse(recorder))
    document = _document(page)

    with pytest.raises(BrowserToolError, match="Unable to resolve element handle"):
        await document.click(await _element(document, page, None))
    assert recorder == []


@pytest.mark.unit
async def test_click_rejects_element_from_another_document() -> None:
    page = DummyPage(mouse=DummyMouse([]))
    document = _document(page)
    other = _document(page)

    with pytest.raises(BrowserToolError, match="no longer selected"):
        await document.click(await _element(other, page, {"x": 0.0, "y": 0.0, "width": 10.0, "height": 10.0}))


@pytest.mark.unit
async def test_drag_presses_on_source_and_releases_on_target() -> None:
    recorder: list[str] = []
    page = DummyPage(mouse=DummyMouse(recorder))
    document = _document(page)

    await document.drag(
        await _element(document, page, {"x": 10.0, "y": 20.0, "width": 80.0, "height": 40.0}, ref="1"),
        await _element(document, page, {"x": 200.0, "y": 160.0, "width": 60.0, "height": 60.0}, ref="2"),
    )

    assert recorder.count("down") == 1
    assert recorder.count("up") == 1
    down_index = recorder.index("down")
    up_index = recorder.index("up")
    assert down_index < up_index
    assert any(entry.startswith("move:") for entry in recorder[down_index + 1 : up_index])


@pytest.mark.unit
async def test_drag_rejects_target_without_geometry_or_mouse() -> None:
    source_box = {"x": 0.0, "y": 0.0, "width": 40.0, "height": 40.0}
    page = DummyPage(mouse=DummyMouse([]))
    document = _document(page)

    with pytest.raises(BrowserToolError):
        await document.drag(
            await _element(document, page, source_box, ref="1"),
            await _element(document, page, {"x": 0, "y": 0, "width": 0, "height": 0}, ref="2"),
        )

    no_mouse_page = DummyPage(mouse=None)
    no_mouse = _document(no_mouse_page)
    with pytest.raises(BrowserToolError):
        await no_mouse.drag(
            await _element(no_mouse, no_mouse_page, source_box, ref="1"),
            await _element(no_mouse, no_mouse_page, source_box, ref="2"),
        )


@pytest.mark.unit
async def test_type_text_clears_then_types_each_character() -> None:
    recorder: list[str] = []
    page = DummyPage(keyboard=DummyKeyboard(recorder))
    document = _document(page)
    element = await _element(document, page, None)

    await document.type_text(element, "ab", clear_existing=True)
    assert recorder == ["press:Control+A:0", "press:Backspace:0", "type:a", "type:b"]

    recorder.clear()
    await document.type_text(element, "xyz", clear_existing=False)
    assert recorder == ["type:x", "type:y", "type:z"]


@pytest.mark.unit
async def test_press_keys_holds_modifiers_around_the_base_key() -> None:
    recorder: list[str] = []
    document = _document(DummyPage(keyboard=DummyKeyboard(recorder)))

    await document.press_keys(["Control+Shift+P"])

    assert recorder == [
        "down:Control",
        "down:Shift",
        "press:P:0",
        "up:Shift",
        "up:Control",
    ]

    no_keyboard = _document(DummyPage(keyboard=None))
    with pytest.raises(BrowserToolError):
        await no_keyboard.press_keys(["Enter"])


@pytest.mark.unit
async def test_press_and_hold_moves_presses_then_releases() -> None:
    recorder: list[str] = []
    page = DummyPage(mouse=DummyMouse(recorder))
    document = _document(page)

    await document.press_and_hold(
        await _element(document, page, {"x": 50.0, "y": 60.0, "width": 120.0, "height": 50.0}),
        duration_ms=50,
    )

    assert any(entry.startswith("move:") for entry in recorder)
    assert recorder.count("down") == 1
    assert recorder.count("up") == 1
    assert recorder.index("down") < recorder.index("up")


@pytest.mark.unit
async def test_press_and_hold_rejects_stale_element_before_pointer_input() -> None:
    recorder: list[str] = []
    page = DummyPage(mouse=DummyMouse(recorder))
    document = _document(page, page.main_frame)

    with pytest.raises(BrowserToolError, match="Unable to resolve element handle"):
        await document.press_and_hold(await _element(document, page, None), duration_ms=100)

    assert recorder == []


@pytest.mark.unit
async def test_press_and_hold_requires_a_mouse() -> None:
    page = DummyPage(mouse=None)
    document = _document(page)

    with pytest.raises(BrowserToolError):
        await document.press_and_hold(
            await _element(document, page, {"x": 10.0, "y": 10.0, "width": 40.0, "height": 40.0}),
            duration_ms=100,
        )
