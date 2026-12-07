"""Settling uses the selected document and reports bounded phase outcomes."""

from unittest.mock import AsyncMock, MagicMock

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from browser import Document
from settings import BrowserHumanConfig, BrowserWaitConfig
from tests.unit.browser.fake_devtools import FakeDevToolsContext


def _document(evaluate: AsyncMock, *, load_error: Exception | None = None) -> tuple[Document, MagicMock, FakeDevToolsContext]:
    frame = MagicMock(spec=Frame)
    frame.wait_for_load_state = AsyncMock(side_effect=load_error)
    devtools = FakeDevToolsContext(evaluate)
    frame.page.context = devtools
    return Document(frame=frame, page=MagicMock(spec=Page), human=BrowserHumanConfig()), frame, devtools


async def test_settling_evaluates_all_phases_in_the_selected_frame():
    evaluate = AsyncMock(side_effect=[None, True, None])
    document, frame, devtools = _document(evaluate)
    waits = BrowserWaitConfig()

    timings = await document.settle(waits)

    frame.wait_for_load_state.assert_awaited_once_with("load", timeout=waits.load_timeout_ms)
    assert evaluate.await_count == 3
    assert devtools.evaluated_frames == [frame, frame, frame]
    frame.evaluate.assert_not_called()
    frame.wait_for_function.assert_not_called()
    assert not timings.dom_quiet_timed_out
    assert timings.error is None


async def test_dom_deadline_marks_timeout_and_still_waits_for_animations():
    evaluate = AsyncMock(side_effect=[None, False, None])
    document, _frame, _devtools = _document(evaluate)

    timings = await document.settle(BrowserWaitConfig())

    assert timings.dom_quiet_timed_out
    assert evaluate.await_count == 3
    assert timings.error is None


async def test_load_timeout_does_not_skip_rendering_settle_phases():
    evaluate = AsyncMock(side_effect=[None, True, None])
    document, _frame, _devtools = _document(evaluate, load_error=PlaywrightTimeoutError("load timed out"))

    timings = await document.settle(BrowserWaitConfig())

    assert timings.load_timed_out
    assert evaluate.await_count == 3
    assert timings.error is None


async def test_document_replacement_ends_settling_with_its_error():
    evaluate = AsyncMock(side_effect=PlaywrightError("Execution context was destroyed"))
    document, _frame, _devtools = _document(evaluate)

    timings = await document.settle(BrowserWaitConfig())

    assert timings.error == "Execution context was destroyed"
    assert evaluate.await_count == 1
