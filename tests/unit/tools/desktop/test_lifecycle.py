"""Unit tests for desktop lifecycle management."""

from __future__ import annotations

import pytest

from tests.unit.tools.desktop.support import FakeDesktop
from tools import DesktopExecError


@pytest.mark.unit
@pytest.mark.asyncio
async def test_start_desktop_does_nothing_when_running(desktop: FakeDesktop, desktop_tools):
    """A healthy desktop is not started again."""
    await desktop_tools.start_desktop()
    assert desktop.root_commands == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_start_desktop_launches_and_waits(desktop: FakeDesktop, desktop_tools):
    """A stopped desktop is launched as root and polled until healthy."""
    desktop.running = False
    desktop.processes_alive = False
    await desktop_tools.start_desktop()
    assert len(desktop.root_commands) == 1
    assert "Xvfb :99" in desktop.root_commands[0]
    assert desktop.running


@pytest.mark.unit
@pytest.mark.asyncio
async def test_start_desktop_raises_when_desktop_never_comes_up(desktop: FakeDesktop, desktop_tools):
    """Startup gives up with DesktopExecError when health checks never pass."""
    desktop.running = False
    desktop.health_failures_before_ready = 10_000
    with pytest.raises(DesktopExecError, match="did not come up"):
        await desktop_tools.start_desktop()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_tool_notifies_ui_when_already_running(desktop: FakeDesktop, desktop_tools, published):
    """Using a desktop tool shows the desktop panel without restarting it."""
    await desktop_tools.read_screen()
    assert [event.payload.type for event in published] == ["desktop_active"]
    assert published[-1].payload.resolution == "1280x720"
    assert desktop.root_commands == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_tool_waits_for_booting_desktop(desktop: FakeDesktop, desktop_tools, published):
    """A desktop that is still booting is polled until ready, then announced."""
    desktop.processes_alive = False
    desktop.health_failures_before_ready = 2
    await desktop_tools.read_screen()
    assert [event.payload.type for event in published] == ["desktop_active"]
    assert desktop.root_commands == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_tool_restarts_unresponsive_desktop(desktop: FakeDesktop, desktop_tools, published):
    """Live processes with an unresponsive X server trigger a restart."""
    desktop.health_failures_before_ready = 1
    await desktop_tools.read_screen()
    assert [cmd.split()[0] for cmd in desktop.root_commands] == ["pkill", "export"]
    assert [event.payload.type for event in published] == ["desktop_active"]
