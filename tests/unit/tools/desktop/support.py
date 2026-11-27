"""Fake desktop shell and event recording for desktop tool tests."""

from __future__ import annotations

import json
import shlex
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from agent_core import AgentCapabilities, ExecutionContext
from events import ExecutionControl

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


def _is_check(cmd: str) -> bool:
    return any(check in cmd for check in ("pgrep ", "a11y_tree.py"))


class FakeDesktop:
    """Answers desktop shell commands the way a real desktop would."""

    def __init__(self) -> None:
        self.commands: list[str] = []
        self.root_commands: list[str] = []
        self.running = True
        self.processes_alive = True
        self.health_failures_before_ready = 0
        self.a11y: list[dict[str, Any]] = [
            {"role": "push button", "label": "Save", "x": 90, "y": 40, "w": 60, "h": 30},
            {"role": "push button", "label": "Cancel", "x": 160, "y": 40, "w": 60, "h": 30},
        ]
        self.write_screenshot = True
        self.output: tuple[bytes, bytes, int] | None = None
        self.raise_on_spawn: Exception | None = None

    @property
    def actions(self) -> list[str]:
        return [cmd for cmd in self.commands if not _is_check(cmd)]

    def respond(self, cmd: str) -> tuple[bytes, bytes, int]:
        if "xdotool getmouselocation" in cmd:
            if self.health_failures_before_ready > 0:
                self.health_failures_before_ready -= 1
                return b"", b"", 0
            return (b"ok\n" if self.running else b""), b"", 0
        if cmd.startswith("pgrep -x Xvfb"):
            return (b"ok\n" if self.processes_alive else b""), b"", 0
        if "a11y_tree.py" in cmd:
            return json.dumps(self.a11y).encode(), b"", 0
        if cmd.startswith("scrot "):
            if self.write_screenshot:
                Path(cmd.split()[-1]).write_bytes(PNG_BYTES)
            return b"", b"", 0
        if cmd.startswith("pkill"):
            self.running = False
            self.processes_alive = False
            return b"", b"", 0
        if "startxfce4" in cmd:
            self.running = True
            self.processes_alive = True
            return b"started\n", b"", 0
        if self.output is not None:
            return self.output
        return b"", b"", 0

    async def spawn(self, shell_cmd: str, **_kwargs: Any) -> MagicMock:
        parts = shlex.split(shell_cmd)
        inner = parts[-1].split("; ", 1)[1]
        if self.raise_on_spawn is not None and not _is_check(inner):
            raise self.raise_on_spawn
        self.commands.append(inner)
        if parts[0] == "sudo":
            self.root_commands.append(inner)
        stdout, stderr, returncode = self.respond(inner)
        proc = MagicMock()
        proc.returncode = returncode

        async def communicate() -> tuple[bytes, bytes]:
            return stdout, stderr

        proc.communicate = communicate
        return proc


def install_fake_desktop(monkeypatch: pytest.MonkeyPatch) -> FakeDesktop:
    fake = FakeDesktop()

    async def _no_sleep(_delay: float, result: Any = None) -> Any:
        return result

    monkeypatch.setattr("asyncio.create_subprocess_shell", fake.spawn)
    monkeypatch.setattr("asyncio.sleep", _no_sleep)
    return fake


@contextmanager
def recorded_events() -> Iterator[MagicMock]:
    sink = MagicMock()
    context = ExecutionContext(
        execution_id="root",
        conversation_id="conv",
        run_id="run",
        event_sink=sink,
        control=ExecutionControl(),
    )
    with context.bind("agent", AgentCapabilities([])):
        yield sink


def published_payload_types(sink: MagicMock) -> list[str]:
    return [call.args[0].payload.type for call in sink.add_event.call_args_list]

