"""Unit tests for desktop lifecycle management."""

from __future__ import annotations

import pytest

from tests.unit.tools.desktop.support import FakeDesktop, published_payload_types, recorded_events
from tools import DesktopExecError, read_screen, start_desktop


@pytest.mark.unit
@pytest.mark.asyncio
async def test_start_desktop_does_nothing_when_running(desktop: FakeDesktop):
    """A healthy desktop is not started again."""
    await start_desktop()
    assert desktop.root_commands == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_start_desktop_launches_and_waits(desktop: FakeDesktop):
    """A stopped desktop is launched as root and polled until healthy."""
    desktop.running = False
    desktop.processes_alive = False
    await start_desktop()
    assert len(desktop.root_commands) == 1
    assert "Xvfb :99" in desktop.root_commands[0]
    assert desktop.running


@pytest.mark.unit
@pytest.mark.asyncio
async def test_start_desktop_raises_when_desktop_never_comes_up(desktop: FakeDesktop):
    """Startup gives up with DesktopExecError when health checks never pass."""
    desktop.running = False
    desktop.health_failures_before_ready = 10_000
    with pytest.raises(DesktopExecError, match="did not come up"):
        await start_desktop()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_tool_notifies_ui_when_already_running(desktop: FakeDesktop):
    """Using a desktop tool shows the desktop panel without restarting it."""
    with recorded_events() as sink:
        await read_screen()
    assert published_payload_types(sink) == ["desktop_active"]
    assert sink.add_event.call_args.args[0].payload.resolution == "1280x720"
    assert desktop.root_commands == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_tool_waits_for_booting_desktop(desktop: FakeDesktop):
    """A desktop that is still booting is polled until ready, then announced."""
    desktop.processes_alive = False
    desktop.health_failures_before_ready = 2
    with recorded_events() as sink:
        await read_screen()
    assert published_payload_types(sink) == ["desktop_active"]
    assert desktop.root_commands == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_tool_restarts_unresponsive_desktop(desktop: FakeDesktop):
    """Live processes with an unresponsive X server trigger a restart."""
    desktop.health_failures_before_ready = 1
    with recorded_events() as sink:
        await read_screen()
    assert [cmd.split()[0] for cmd in desktop.root_commands] == ["pkill", "export"]
    assert published_payload_types(sink) == ["desktop_active"]
