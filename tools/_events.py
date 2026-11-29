"""Event payloads the agent tools publish for the UI."""

from collections.abc import Callable
from typing import Literal

from events import AgentEvent, EventPayload

Publish = Callable[[AgentEvent], None]


class AudioPlaybackPayload(EventPayload):
    """Emitted when the agent wants to play audio directly in the browser.

    Attributes:
        type: Discriminator; always "audio_playback".
        content_type: MIME type of the audio (e.g. "audio/mpeg").
        content: Base64-encoded audio content.
    """

    type: Literal["audio_playback"]
    content_type: str
    content: str  # base64 encoded


class TerminalOutputPayload(EventPayload):
    """Emitted when a bash command starts or completes in the virtual computer.

    Two events are published per command: one with ``status="running"`` before
    execution begins (carrying only the command text), and one with
    ``status="completed"`` after execution finishes (carrying output and exit
    code).  Both share the same ``cmd_id`` so the frontend can correlate them.

    Attributes:
        type: Discriminator; always "terminal_output".
        cmd_id: Unique identifier linking the running/completed pair.
        cmd: The command that was executed.
        status: Either "running" or "completed".
        stdout: Standard output text, if any.
        stderr: Standard error text, if any.
        exit_code: Exit code of the command, if available.
    """

    type: Literal["terminal_output"]
    cmd_id: str
    cmd: str
    status: Literal["running", "streaming", "completed"] = "completed"
    stdout: str | None = None
    stderr: str | None = None
    exit_code: int | None = None


class DesktopActivePayload(EventPayload):
    """Emitted when the desktop environment starts to signal the UI.

    Attributes:
        type: Discriminator; always "desktop_active".
        resolution: Desktop resolution string (e.g. "1280x720").
    """

    type: Literal["desktop_active"]
    resolution: str


class BrowserScreenshotPayload(EventPayload):
    """Metadata for browser screenshot events.

    Attributes:
        type: Discriminator; always "browser_screenshot".
        url: The current URL of the browser page.
        title: The page title.
        screenshot: Base64-encoded PNG screenshot of the viewport, or None for
            a reconcile-only event (e.g. after a tab closes, which produces no
            screenshot) that carries just the open-tab set.
        tab_id: Stable tab ID this screenshot belongs to.  The UI uses
            it to route screenshots into per-tab thumbnail slots. None on a
            reconcile-only event.
        open_tab_ids: Stable IDs of all currently-open tabs at capture time.
            The UI reconciles its thumbnail set against this so tabs that have
            since closed are pruned rather than lingering as stale thumbnails.
    """

    type: Literal["browser_screenshot"]
    url: str
    title: str
    screenshot: str | None = None  # base64 PNG; None = reconcile-only event
    tab_id: int | None = None
    open_tab_ids: list[int] | None = None
