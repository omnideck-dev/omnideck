"""Unit tests for running shell commands on the desktop."""

import pytest

from tests.unit.tools.desktop.support import FakeDesktop
from tools import DesktopExecError


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_shell_returns_output_on_success(desktop: FakeDesktop, desktop_tools):
    """Successful commands return their stdout."""
    desktop.output = (b"hello\n", b"", 0)
    assert await desktop_tools.desktop_shell("echo hello") == "hello"
    assert desktop.actions == ["echo hello"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_shell_returns_stderr_on_failure(desktop: FakeDesktop, desktop_tools):
    """A non-zero exit still returns the command output."""
    desktop.output = (b"", b"error msg", 1)
    assert await desktop_tools.desktop_shell("false") == "error msg"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_shell_reports_ok_for_silent_commands(desktop: FakeDesktop, desktop_tools):
    """A command with no output returns a plain acknowledgement."""
    assert await desktop_tools.desktop_shell("true") == "ok"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_shell_sets_display(desktop: FakeDesktop, monkeypatch: pytest.MonkeyPatch, desktop_tools):
    """Commands run with DISPLAY exported for the user desktop."""
    shells: list[str] = []
    original = desktop.spawn

    async def _spy(shell_cmd: str, **kwargs):
        shells.append(shell_cmd)
        return await original(shell_cmd, **kwargs)

    monkeypatch.setattr("asyncio.create_subprocess_shell", _spy)
    await desktop_tools.desktop_shell("wmctrl -l")
    assert "export DISPLAY=:99; wmctrl -l" in shells[-1]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_desktop_shell_wraps_spawn_errors(desktop: FakeDesktop, desktop_tools):
    """A failure to start the command surfaces as DesktopExecError."""
    desktop.raise_on_spawn = OSError("no shell")
    with pytest.raises(DesktopExecError, match="no shell"):
        await desktop_tools.desktop_shell("echo hi")
