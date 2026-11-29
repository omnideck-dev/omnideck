"""Unit tests for desktop tools."""

from __future__ import annotations

import base64


import pytest

from llm import ProviderError
from tests.unit.tools.desktop.support import PNG_BYTES, FakeDesktop, make_desktop
from tests.unit.tools.vision_support import VisionProvider


# ── read_screen ──────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_screen_includes_a11y_elements(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.read_screen() includes numbered interactive elements from a11y tree."""
    result = await desktop_tools.read_screen()
    assert "[1]" in result
    assert "Save" in result
    assert "[2]" in result
    assert "Cancel" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_screen_a11y_shows_click_coordinates(desktop: FakeDesktop, desktop_tools):
    """a11y elements include center-point click coordinates."""
    result = await desktop_tools.read_screen()
    # Save button: x=90, y=40, w=60, h=30 → center (120, 55)
    assert "(120, 55)" in result


@pytest.mark.unit
@pytest.mark.asyncio
async def test_read_screen_empty_a11y(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.read_screen() returns fallback text when a11y tree is empty."""
    desktop.a11y = []
    result = await desktop_tools.read_screen()
    assert "no interactive elements" in result.lower()


# ── describe_screen ──────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_returns_vision_response(desktop: FakeDesktop, tmp_path):
    """describe_screen() sends the screenshot and returns the vision model's text."""
    provider = VisionProvider("A desktop with a terminal and file manager.")
    result = await make_desktop(tmp_path, provider).describe_screen()
    assert "terminal" in result.lower()
    assert "file manager" in result.lower()
    assert provider.images == [base64.b64encode(PNG_BYTES).decode("ascii")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_capture_failure(desktop: FakeDesktop, tmp_path):
    """describe_screen() returns an error when the screenshot is missing."""
    desktop.write_screenshot = False
    result = await make_desktop(tmp_path, VisionProvider()).describe_screen()
    assert "error" in result.lower()
    assert "screenshot" in result.lower()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_vision_model_failure(desktop: FakeDesktop, tmp_path):
    """describe_screen() returns an error when the vision model fails."""
    provider = VisionProvider(ProviderError("model timeout", retryable=False))
    result = await make_desktop(tmp_path, provider).describe_screen()
    assert "error" in result.lower()
    assert "model timeout" in result.lower()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_describe_screen_empty_response(desktop: FakeDesktop, tmp_path):
    """describe_screen() returns an error when the vision model returns nothing."""
    result = await make_desktop(tmp_path, VisionProvider("")).describe_screen()
    assert "error" in result.lower()
    assert "empty" in result.lower()


# ── mouse actions ─────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_click_executes_xdotool(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.mouse_click() runs xdotool with --sync mousemove."""
    result = await desktop_tools.mouse_click(100, 200, button="left")
    assert desktop.actions == [
        "xdotool mousemove --sync 100 200 click 1",
    ]
    assert isinstance(result, str)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_click_right_button(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.mouse_click() maps 'right' to button 3."""
    await desktop_tools.mouse_click(50, 50, button="right")
    assert desktop.actions == [
        "xdotool mousemove --sync 50 50 click 3",
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_double_click(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.mouse_double_click() runs xdotool with --repeat 2."""
    await desktop_tools.mouse_double_click(300, 400)
    assert desktop.actions == [
        "xdotool mousemove --sync 300 400 click --repeat 2 --delay 100 1",
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mouse_drag(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.mouse_drag() runs --sync mousedown/mousemove/mouseup sequence."""
    await desktop_tools.mouse_drag(10, 20, 100, 200)
    assert desktop.actions == [
        "xdotool mousemove --sync 10 20 mousedown 1 "
        "mousemove --sync 100 200 mouseup 1",
    ]


# ── keyboard ──────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_keyboard_type(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.keyboard_type() uses xdotool type with chunking."""
    await desktop_tools.keyboard_type("hello world")
    cmd_arg = desktop.actions[-1]
    assert "xdotool type" in cmd_arg
    assert "hello world" in cmd_arg


@pytest.mark.unit
@pytest.mark.asyncio
async def test_keyboard_press(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.keyboard_press() runs xdotool key."""
    await desktop_tools.keyboard_press("ctrl+c")
    assert desktop.actions == [
        "xdotool key -- ctrl+c",
    ]


# ── scroll ────────────────────────────────────────────────────────────


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_down(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.scroll() with direction='down' uses button 5."""
    await desktop_tools.scroll(640, 360, direction="down", clicks=5)
    assert desktop.actions == [
        "xdotool mousemove --sync 640 360 click --repeat 5 5",
    ]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_scroll_up(desktop: FakeDesktop, desktop_tools):
    """desktop_tools.scroll() with direction='up' uses button 4."""
    await desktop_tools.scroll(640, 360, direction="up", clicks=3)
    assert desktop.actions == [
        "xdotool mousemove --sync 640 360 click --repeat 3 4",
    ]
