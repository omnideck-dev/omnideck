"""Settle a browser document before rendering its parsed representation."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    Frame,
    Page,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from browser._core._evaluation import evaluate_frame
from settings import BrowserWaitConfig

logger = logging.getLogger(__name__)


@dataclass
class SettleTimings:
    """Per-phase timing data from document settling."""

    load_ms: float = 0
    load_timed_out: bool = False
    font_ms: float = 0
    font_timed_out: bool = False
    dom_quiet_ms: float = 0
    dom_quiet_timed_out: bool = False
    animation_ms: float = 0
    animation_timed_out: bool = False
    error: str | None = None

    @property
    def total_ms(self) -> float:
        """Return total time spent across all settle phases."""
        return self.load_ms + self.font_ms + self.dom_quiet_ms + self.animation_ms

    @property
    def phases(self) -> list[tuple[str, float, bool]]:
        """Return (name, duration_ms, timed_out) for each phase."""
        return [
            ("page load", self.load_ms, self.load_timed_out),
            ("fonts", self.font_ms, self.font_timed_out),
            ("DOM quiet", self.dom_quiet_ms, self.dom_quiet_timed_out),
            ("animations", self.animation_ms, self.animation_timed_out),
        ]


async def _settle_frame(
    frame: Page | Frame,
    *,
    waits: BrowserWaitConfig,
) -> SettleTimings:
    """Wait for network, fonts, DOM, and CSS animation activity to quiet.

    Four phases run in sequence:

    1. **Page load** — waits for the document's normal ``load`` lifecycle
       event. This catches resources that affect rendering without blocking
       on analytics, polling, and other background traffic after the useful
       DOM is ready.
    2. **Web fonts** — ``document.fonts.ready`` ensures fonts are parsed
       and applied before rendering, preventing text reflow (FOUT).
       Resolves near-instantly when fonts are already complete.
    3. **DOM quiet** — a MutationObserver waits for a window of no
       significant mutations (ignores form-input value changes).  Also
       observes open shadow roots so web-component updates are caught.
    4. **CSS animations** — waits for short animations (≤ 1 s) to
       finish so modal slide-ins, fades, and skeleton transitions are
       fully rendered.  Capped to avoid blocking on infinite loops.

    Returns:
        SettleTimings with per-phase durations.
    """
    timings = SettleTimings()
    frame = frame.main_frame if isinstance(frame, Page) else frame
    try:
        # Phase 1: document load. ``networkidle`` is deliberately avoided:
        # it commonly spends seconds waiting for analytics and other background
        # requests after the useful DOM has stopped changing.
        t0 = time.monotonic()
        try:
            await frame.wait_for_load_state(
                "load",
                timeout=waits.load_timeout_ms,
            )
        except PlaywrightTimeoutError:
            timings.load_timed_out = True
        timings.load_ms = (time.monotonic() - t0) * 1000

        # Phase 2: web fonts
        font_timeout_ms = max(0, waits.font_timeout_ms)
        font_js = f"""async () => {{
            try {{
                await Promise.race([
                    document.fonts.ready,
                    new Promise(r => setTimeout(r, {font_timeout_ms})),
                ]);
            }} catch {{}}
        }}"""
        t0 = time.monotonic()
        try:
            await evaluate_frame(frame, font_js)
        except PlaywrightTimeoutError:
            timings.font_timed_out = True
        timings.font_ms = (time.monotonic() - t0) * 1000

        # Phase 3: DOM quiet window (including shadow roots)
        dom_quiet_ms = max(0, waits.dom_quiet_window_ms)
        dom_timeout_ms = max(0, waits.dom_mutation_timeout_ms)
        dom_js = f"""() => {{
            return new Promise((resolve) => {{
                const quiet = {dom_quiet_ms};
                const observeOpts = {{ childList: true, subtree: true, attributes: true, characterData: true }};

                const isSignificant = (mutations) => mutations.some(m => {{
                    if (m.type === 'attributes' && m.attributeName === 'value') {{
                        const t = m.target;
                        if (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA') return false;
                    }}
                    if (m.type === 'characterData') {{
                        let n = m.target.parentNode;
                        while (n) {{
                            if (n.tagName === 'INPUT' || n.tagName === 'TEXTAREA') return false;
                            n = n.parentNode;
                        }}
                    }}
                    return true;
                }});

                let quietTimer;
                let deadlineTimer;
                let settled = false;
                const finish = (result) => {{
                    if (settled) return;
                    settled = true;
                    obs.disconnect();
                    clearTimeout(quietTimer);
                    clearTimeout(deadlineTimer);
                    resolve(result);
                }};
                const resetTimer = () => {{
                    if (settled) return;
                    clearTimeout(quietTimer);
                    quietTimer = setTimeout(() => finish(true), quiet);
                }};

                const callback = (mutations) => {{
                    if (settled) return;
                    if (isSignificant(mutations)) resetTimer();
                    // Watch for new shadow roots in added nodes
                    for (const m of mutations) {{
                        if (m.type !== 'childList') continue;
                        for (const node of m.addedNodes) {{
                            if (node.nodeType === 1) observeShadowRoots(node);
                        }}
                    }}
                }};

                const obs = new MutationObserver(callback);

                // Recursively find and observe all open shadow roots
                const observeShadowRoots = (root) => {{
                    try {{
                        const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
                        let el = walker.currentNode;
                        while (el) {{
                            if (el.shadowRoot) {{
                                obs.observe(el.shadowRoot, observeOpts);
                                // Also walk inside the shadow root
                                observeShadowRoots(el.shadowRoot);
                            }}
                            el = walker.nextNode();
                        }}
                    }} catch {{}}
                }};

                deadlineTimer = setTimeout(() => finish(false), {dom_timeout_ms});
                resetTimer();
                try {{
                    obs.observe(document, observeOpts);
                    observeShadowRoots(document);
                }} catch {{
                    finish(true);
                }}
            }});
        }}"""
        t0 = time.monotonic()
        try:
            timings.dom_quiet_timed_out = await evaluate_frame(frame, dom_js) is False
        except PlaywrightTimeoutError:
            timings.dom_quiet_timed_out = True
        timings.dom_quiet_ms = (time.monotonic() - t0) * 1000

        # Phase 4: wait for short CSS animations to finish.
        # Only waits on animations with duration ≤ 1s (modal fades,
        # slide-ins, skeleton transitions).  Long/infinite animations
        # are ignored.  The whole phase is capped at animation_timeout_ms.
        anim_timeout_ms = max(0, waits.animation_timeout_ms)
        anim_js = f"""async () => {{
            try {{
                const anims = document.getAnimations().filter(a => {{
                    try {{
                        const d = a.effect?.getComputedTiming()?.duration;
                        return typeof d === 'number' && d <= 1000;
                    }} catch {{ return false; }}
                }});
                if (anims.length > 0) {{
                    await Promise.race([
                        Promise.allSettled(anims.map(a => a.finished)),
                        new Promise(r => setTimeout(r, {anim_timeout_ms})),
                    ]);
                }}
            }} catch {{}}
        }}"""
        t0 = time.monotonic()
        try:
            await evaluate_frame(frame, anim_js)
        except PlaywrightTimeoutError:
            timings.animation_timed_out = True
        timings.animation_ms = (time.monotonic() - t0) * 1000
    except PlaywrightError as exc:
        timings.error = str(exc)

    return timings


__all__ = ["SettleTimings"]
