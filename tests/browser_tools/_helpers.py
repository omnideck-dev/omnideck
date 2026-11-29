"""Small helpers for asserting against browse_page/click/fill_field output.

The tools render each interactive element as a ``[ref] [role] name`` line
(optionally with a ``= value`` or ``(checked)`` suffix). Tests need the ref
number to feed back into ``click``/``fill_field``, so parse it out by role
and name substring rather than hard-coding ref numbers (which shift as the
page changes).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from pathlib import Path

from browser import Browser
from events import AgentEvent
from providers import VisionModel
from settings import BrowserToolsConfig, SettingsFile
from tools import BrowserTools

_LINE = re.compile(r"\[(\d+)\]\s+\[([a-z]+)\]\s*(.*)")


def page_body(view: str) -> str:
    """Return the rendered body of a page view, minus the header lines.

    The ``[Page: ...]`` and ``[Viewport: ...]`` lines carry a random port and the
    live scroll position, so a test that pins the exact text the agent sees would
    be flaky on them. Everything else is what the agent actually reads.
    """
    kept = [
        line
        for line in view.splitlines()
        if not line.startswith("[Page:") and not line.startswith("[Viewport:")
    ]
    return "\n".join(kept).strip()


def find_ref(view: str, *, role: str | None = None, name: str | None = None) -> str | None:
    """Return the ref of the first element matching *role* and *name*.

    *name* matches as a case-insensitive substring of the rendered name.
    Returns ``None`` when nothing matches.
    """
    for raw in view.splitlines():
        match = _LINE.match(raw.strip())
        if match is None:
            continue
        ref, matched_role, matched_name = match.groups()
        if role is not None and matched_role != role:
            continue
        if name is not None and name.lower() not in matched_name.lower():
            continue
        return ref
    return None


LONG_ARTICLE_SECTIONS = 80
LONG_ARTICLE_MATCH_SECTION = 70


def long_article_html() -> str:
    """A page whose markdown spans several read_page chunks.

    Only one section mentions a spectrograph, so a search has exactly one match.
    """
    sections = []
    for number in range(1, LONG_ARTICLE_SECTIONS + 1):
        paragraph = f"Observation log entry {number} records a quiet night of routine imaging. " * 12
        if number == LONG_ARTICLE_MATCH_SECTION:
            paragraph += "The spectrograph was recalibrated before dawn."
        sections.append(f"<h2>Section {number}</h2><p>{paragraph}</p>")
    body = "".join(sections)
    return f"<!doctype html><html><head><title>Long log</title></head><body><h1>Long log</h1>{body}</body></html>"


def browser_tools_for(
    home: Path,
    current_browser: Callable[[], Awaitable[Browser]],
    publish: Callable[[AgentEvent], None],
    config: BrowserToolsConfig | None = None,
) -> BrowserTools:
    """The real browser tools over ``current_browser``, saving pages into ``home``."""
    return BrowserTools(
        current_browser=current_browser, publish=publish,
        vision=VisionModel(SettingsFile(home), lambda _name: None), home_dir=home,
        config=config or BrowserToolsConfig(),
    )
