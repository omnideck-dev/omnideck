"""Desktop interaction tools for the desktop agent.

Provides two observation tools:
- read_screen() — fast a11y tree listing interactive elements with coordinates
- describe_screen() — vision model description of what's visible on screen

Action tools (mouse/keyboard) return the a11y tree after each action.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import shlex
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rich.console import Console

from tools._desktop._lifecycle import DesktopLifecycle
from tools._desktop._screenshot import DesktopScreenshot
from utility_models import VisionModel

logger = logging.getLogger(__name__)

# Post-action settle delay before observation
_SETTLE_DELAY_S = 2.0

# Lazy-initialised Rich console for panel logging.
_console: Console | None = None


def _get_console() -> Console:
    global _console  # noqa: PLW0603
    if _console is None:
        from rich.console import Console
        _console = Console(stderr=True)
    return _console


def _log_desktop_panel(
    tool_name: str,
    *,
    elements: list[dict[str, Any]],
    args: str = "",
    elapsed_ms: float = 0,
) -> None:
    """Emit a Rich panel summarising a desktop tool call and its observation."""
    if not logger.isEnabledFor(logging.INFO):
        return

    from rich.panel import Panel
    from rich.text import Text

    body = Text()

    if not elements:
        body.append("(no interactive elements found)", style="dim italic")
    else:
        # Group elements by window, matching _format_a11y_tree layout.
        groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for i, el in enumerate(elements, 1):
            window = el.get("window") or "(desktop)"
            groups.setdefault(window, []).append((i, el))

        for window, items in groups.items():
            body.append(f"[{window}]\n", style="bold")
            for i, el in items:
                cx = el["x"] + el["w"] // 2
                cy = el["y"] + el["h"] // 2
                role = el.get("role") or "unknown"
                label = el.get("label") or ""
                states = el.get("states")
                state_str = " ({})".format(", ".join(states)) if states else ""

                body.append(f"  [{i}] ", style="bold cyan")
                body.append(f"[{role}] ", style="dim")
                body.append(label + state_str)
                body.append(f" @ ({cx}, {cy})\n", style="dim")

    title_parts = [f"[bold cyan]{tool_name}[/bold cyan]"]
    if args:
        title_parts.append(f"[dim]{args}[/dim]")
    title = "  ".join(title_parts)

    subtitle_parts = []
    if elapsed_ms > 0:
        subtitle_parts.append(f"[bold]{elapsed_ms:.0f}ms[/bold]")
    subtitle_parts.append(f"{len(elements)} elements")
    subtitle = "  ".join(subtitle_parts)

    _get_console().print(Panel(
        body,
        title=title,
        subtitle=subtitle,
        border_style="dim",
        expand=False,
    ))


def _format_a11y_tree(elements: list[dict[str, Any]]) -> str:
    """Format a11y elements grouped by window for the agent."""
    if not elements:
        return ""

    # Group elements by window
    groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for i, el in enumerate(elements, 1):
        window = el.get("window") or "(desktop)"
        groups.setdefault(window, []).append((i, el))

    lines = ["INTERACTIVE ELEMENTS:"]
    for window, items in groups.items():
        lines.append(f"  [{window}]")
        for i, el in items:
            cx = el["x"] + el["w"] // 2
            cy = el["y"] + el["h"] // 2
            role = el.get("role") or "unknown"
            states = el.get("states")
            state_str = " ({})".format(", ".join(states)) if states else ""
            lines.append(f"    [{i}] [{role}] {el['label']}{state_str} — click at ({cx}, {cy})")
    return "\n".join(lines)


_DESCRIBE_PROMPT = (
    "An AI agent needs to understand this desktop to decide its next action. "
    "For each window: title (active/inactive), one-sentence content summary. "
    "Then list any errors, dialogs, or prompts. "
    "Then list key text showing current state. "
    "Bullet points only. Maximum 300 words."
)


class DesktopTools(DesktopLifecycle, DesktopScreenshot):
    """The agent tools that look at and control the desktop."""

    _vision: VisionModel

    async def _get_a11y_tree(self) -> list[dict[str, Any]]:
        """Get the accessibility tree from the container."""
        try:
            raw = await self._run_desktop_cmd(
                "/usr/bin/python3.10 /opt/desktop/a11y_tree.py",
            )
            start = raw.find("[")
            if start == -1:
                return []
            tree = json.loads(raw[start:])
            if not isinstance(tree, list):
                raise ValueError("accessibility tree must be a JSON list")
            return tree
        except Exception:
            logger.debug("a11y tree unavailable", exc_info=True)
            return []

    async def _type_text(self, text: str) -> None:
        """Type text into the focused window.

        Uses xclip + Ctrl+V for text containing non-ASCII characters (emoji,
        Unicode) since xdotool cannot handle multi-byte sequences. Falls back
        to xdotool type for plain ASCII which works more reliably across
        terminal emulators that may not support Ctrl+V paste.
        """
        if text.isascii():
            for i in range(0, len(text), 50):
                chunk = text[i : i + 50]
                await self._run_desktop_cmd(
                    f"xdotool type --clearmodifiers --delay 8 -- {shlex.quote(chunk)}",
                )
        else:
            # Pipe through xclip then paste — handles any Unicode.
            await self._run_desktop_cmd(
                f"printf %s {shlex.quote(text)} | xclip -selection clipboard",
            )
            await self._run_desktop_cmd("xdotool key --clearmodifiers ctrl+v")

    async def _observe(self, tool_name: str = "observe", args: str = "") -> str:
        """Capture the accessibility tree as the desktop observation."""
        t0 = asyncio.get_event_loop().time()
        a11y_elements = await self._get_a11y_tree()
        elapsed_ms = (asyncio.get_event_loop().time() - t0) * 1000
        observation = _format_a11y_tree(a11y_elements) or "(no interactive elements found)"
        _log_desktop_panel(
            tool_name, elements=a11y_elements, args=args, elapsed_ms=elapsed_ms,
        )
        return observation

    async def read_screen(self) -> str:
        """Read the interactive elements currently visible on the desktop.

        Returns a numbered list of interactive elements (buttons, menus,
        text fields, etc.) with their roles, labels, and click coordinates
        from the accessibility tree.

        Returns:
            Numbered element list the agent can use to decide actions.
        """
        await self.ensure_desktop_running()
        return await self._observe("read_screen")

    async def mouse_click(self, x: int, y: int, button: str = "left") -> str:
        """Click at the specified coordinates on the desktop.

        Args:
            x: Horizontal pixel coordinate (0 = left edge).
            y: Vertical pixel coordinate (0 = top edge).
            button: Mouse button — "left", "right", or "middle".

        Returns:
            Observation of the desktop after clicking.
        """
        await self.ensure_desktop_running()
        button_map = {"left": "1", "middle": "2", "right": "3"}
        btn = button_map.get(button, "1")
        await self._run_desktop_cmd(
            f"xdotool mousemove --sync {x} {y} click {btn}",
        )
        await asyncio.sleep(_SETTLE_DELAY_S)
        return await self._observe("mouse_click", args=f"x={x}, y={y}, button={button}")

    async def mouse_double_click(self, x: int, y: int) -> str:
        """Double-click at the specified coordinates on the desktop.

        Args:
            x: Horizontal pixel coordinate.
            y: Vertical pixel coordinate.

        Returns:
            Observation of the desktop after double-clicking.
        """
        await self.ensure_desktop_running()
        await self._run_desktop_cmd(
            f"xdotool mousemove --sync {x} {y} click --repeat 2 --delay 100 1",
        )
        await asyncio.sleep(_SETTLE_DELAY_S)
        return await self._observe("mouse_double_click", args=f"x={x}, y={y}")

    async def mouse_drag(self, x1: int, y1: int, x2: int, y2: int) -> str:
        """Drag from one point to another on the desktop.

        Args:
            x1: Start horizontal coordinate.
            y1: Start vertical coordinate.
            x2: End horizontal coordinate.
            y2: End vertical coordinate.

        Returns:
            Observation of the desktop after dragging.
        """
        await self.ensure_desktop_running()
        await self._run_desktop_cmd(
            f"xdotool mousemove --sync {x1} {y1} mousedown 1 mousemove --sync {x2} {y2} mouseup 1",
        )
        await asyncio.sleep(_SETTLE_DELAY_S)
        return await self._observe(
            "mouse_drag", args=f"({x1},{y1}) -> ({x2},{y2})",
        )

    async def keyboard_type(self, text: str) -> str:
        """Type text on the desktop.

        Uses xdotool keystroke simulation for ASCII text and clipboard paste
        (xclip + Ctrl+V) for Unicode/special characters.

        Args:
            text: The text to type.

        Returns:
            Observation of the desktop after typing.
        """
        await self.ensure_desktop_running()
        await self._type_text(text)
        await asyncio.sleep(_SETTLE_DELAY_S)
        preview = text if len(text) <= 40 else text[:37] + "..."
        return await self._observe("keyboard_type", args=repr(preview))

    async def keyboard_press(self, key: str) -> str:
        """Press a key or key combination on the desktop.

        Args:
            key: Key name or combo, e.g. "Return", "ctrl+c", "alt+F4",
                "ctrl+shift+s". Uses xdotool key names.

        Returns:
            Observation of the desktop after pressing the key.
        """
        await self.ensure_desktop_running()
        await self._run_desktop_cmd(f"xdotool key -- {key}")
        await asyncio.sleep(_SETTLE_DELAY_S)
        return await self._observe("keyboard_press", args=key)

    async def scroll(self, x: int, y: int, direction: str = "down", clicks: int = 3) -> str:
        """Scroll the mouse wheel at the specified position.

        Args:
            x: Horizontal pixel coordinate.
            y: Vertical pixel coordinate.
            direction: Scroll direction — "up" or "down".
            clicks: Number of scroll clicks.

        Returns:
            Observation of the desktop after scrolling.
        """
        await self.ensure_desktop_running()
        btn = "4" if direction == "up" else "5"
        await self._run_desktop_cmd(
            f"xdotool mousemove --sync {x} {y} click --repeat {clicks} {btn}",
        )
        await asyncio.sleep(_SETTLE_DELAY_S)
        return await self._observe(
            "scroll", args=f"x={x}, y={y}, {direction}, clicks={clicks}",
        )

    async def desktop_shell(self, cmd: str) -> str:
        """Run a shell command on the desktop with DISPLAY set automatically.

        Use this for window management (wmctrl), launching GUI apps, or any
        command that needs access to the X11 display.

        Args:
            cmd: The shell command to execute on the desktop.

        Returns:
            Command output.
        """
        await self.ensure_desktop_running()
        output = await self._run_desktop_cmd(cmd)
        return output.strip() or "ok"

    async def describe_screen(self) -> str:
        """Get a vision model description of what is visible on the desktop.

        Captures a screenshot and sends it to a vision model for a detailed
        text description. Use this when you need to understand visual context
        beyond the interactive element list from read_screen().

        Returns:
            Text description of the desktop from the vision model.
        """
        from providers import ProviderError

        await self.ensure_desktop_running()
        t0 = asyncio.get_event_loop().time()

        try:
            screenshot_bytes = await self.capture_screenshot()
        except RuntimeError as exc:
            logger.exception("Failed to capture screenshot for describe_screen")
            return f"Error: Failed to capture screenshot: {exc}"

        encoded = base64.b64encode(screenshot_bytes).decode("ascii")

        try:
            vision = await self._vision.generate(_DESCRIBE_PROMPT, encoded)
        except ValueError as exc:
            return f"Error: {exc}"
        except ProviderError as exc:
            logger.exception("Vision model failed for describe_screen")
            return f"Error: Vision model failed: {exc}"

        answer = vision.text
        if not answer:
            return "Error: Vision model returned an empty response."

        from tools._vision_logging import log_vision_panel

        elapsed_ms = (asyncio.get_event_loop().time() - t0) * 1000
        log_vision_panel(
            "describe_screen", vision.model,
            _DESCRIBE_PROMPT, answer, elapsed_ms,
        )

        return answer
