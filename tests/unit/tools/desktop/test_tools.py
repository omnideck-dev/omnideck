"""Unit tests for desktop tools."""

from __future__ import annotations

import base64


import pytest

from llm import ProviderError
from tests.unit.tools.desktop.support import PNG_BYTES, FakeDesktop
from tools import (
    describe_screen,
    keyboard_press,
    keyboard_type,
    mouse_click,
    mouse_double_click,
    mouse_drag,
    read_screen,
    scroll,
)


# ── read_screen ──────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_screen_includes_a11y_elements(desktop: FakeDesktop):
    """read_screen() includes numbered interactive elements from a11y tree."""
    result = await read_screen()
    assert "[1]" in result
    assert "Save" in result
    assert "[2]" in result
    assert "Cancel" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_screen_a11y_shows_click_coordinates(desktop: FakeDesktop):
    """a11y elements include center-point click coordinates."""
    result = await read_screen()
    # Save button: x=90, y=40, w=60, h=30 → center (120, 55)
    assert "(120, 55)" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_screen_empty_a11y(desktop: FakeDesktop):
    """read_screen() returns fallback text when a11y tree is empty."""
    desktop.a11y = []
    result = await read_screen()
    assert "no interactive elements" in result.lower()


# ── describe_screen ──────────────────────────────────────────────────


def _vision(monkeypatch: pytest.MonkeyPatch, fake) -> None:
    monkeypatch.setattr("providers.vision_generate", fake)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_returns_vision_response(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch):
    """describe_screen() sends the screenshot and returns the vision model's text."""
    seen: list[str] = []

    async def _describe(prompt, image_base64, *, media_type="image/png"):
        seen.append(image_base64)
        return "A desktop with a terminal and file manager."

    _vision(monkeypatch, _describe)
    result = await describe_screen()
    assert "terminal" in result.lower()
    assert "file manager" in result.lower()
    assert seen == [base64.b64encode(PNG_BYTES).decode("ascii")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_no_vision_model(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch):
    """describe_screen() returns an error when no vision model is configured."""

    async def _raises_no_model(*args, **kwargs):
        raise ValueError("No vision model configured. Set one in Settings > System.")

    _vision(monkeypatch, _raises_no_model)
    result = await describe_screen()
    assert result.startswith("Error: No vision model configured")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_capture_failure(desktop: FakeDesktop):
    """describe_screen() returns an error when the screenshot is missing."""
    desktop.write_screenshot = False
    result = await describe_screen()
    assert "error" in result.lower()
    assert "screenshot" in result.lower()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_vision_model_failure(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch):
    """describe_screen() returns an error when the vision model fails."""

    async def _failing_vision(*args, **kwargs):
        raise ProviderError("model timeout", retryable=False)

    _vision(monkeypatch, _failing_vision)
    result = await describe_screen()
    assert "error" in result.lower()
    assert "model timeout" in result.lower()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_empty_response(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch):
    """describe_screen() returns an error when the vision model returns nothing."""

    async def _empty_vision(*args, **kwargs):
        return ""

    _vision(monkeypatch, _empty_vision)
    result = await describe_screen()
    assert "error" in result.lower()
    assert "empty" in result.lower()


# ── mouse actions ─────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_click_executes_xdotool(desktop: FakeDesktop):
    """mouse_click() runs xdotool with --sync mousemove."""
    result = await mouse_click(100, 200, button="left")
    assert desktop.actions == [
        "xdotool mousemove --sync 100 200 click 1",
    ]
    assert isinstance(result, str)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_click_right_button(desktop: FakeDesktop):
    """mouse_click() maps 'right' to button 3."""
    await mouse_click(50, 50, button="right")
    assert desktop.actions == [
        "xdotool mousemove --sync 50 50 click 3",
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_double_click(desktop: FakeDesktop):
    """mouse_double_click() runs xdotool with --repeat 2."""
    await mouse_double_click(300, 400)
    assert desktop.actions == [
        "xdotool mousemove --sync 300 400 click --repeat 2 --delay 100 1",
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_drag(desktop: FakeDesktop):
    """mouse_drag() runs --sync mousedown/mousemove/mouseup sequence."""
    await mouse_drag(10, 20, 100, 200)
    assert desktop.actions == [
        "xdotool mousemove --sync 10 20 mousedown 1 "
        "mousemove --sync 100 200 mouseup 1",
    ]


# ── keyboard ──────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_keyboard_type(desktop: FakeDesktop):
    """keyboard_type() uses xdotool type with chunking."""
    await keyboard_type("hello world")
    cmd_arg = desktop.actions[-1]
    assert "xdotool type" in cmd_arg
    assert "hello world" in cmd_arg


@pytest.mark.unit
@pytest.mark.asyncio
async def test_keyboard_press(desktop: FakeDesktop):
    """keyboard_press() runs xdotool key."""
    await keyboard_press("ctrl+c")
    assert desktop.actions == [
        "xdotool key -- ctrl+c",
    ]


# ── scroll ────────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_down(desktop: FakeDesktop):
    """scroll() with direction='down' uses button 5."""
    await scroll(640, 360, direction="down", clicks=5)
    assert desktop.actions == [
        "xdotool mousemove --sync 640 360 click --repeat 5 5",
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_up(desktop: FakeDesktop):
    """scroll() with direction='up' uses button 4."""
    await scroll(640, 360, direction="up", clicks=3)
    assert desktop.actions == [
        "xdotool mousemove --sync 640 360 click --repeat 3 4",
    ]
