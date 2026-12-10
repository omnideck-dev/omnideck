"""The document browser tools read and the page used for physical input."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame as PlaywrightFrame
from playwright.async_api import Locator, Page

from browser._core._content import CONTENT_HTML_JS
from browser._core._evaluation import NO_ARGUMENT, evaluate_frame
from browser._core._exceptions import BrowserToolError
from browser._core._input import ScrollOutcome, human_scroll

if TYPE_CHECKING:
    from browser._core._settling import SettleTimings
    from settings import BrowserHumanConfig, BrowserWaitConfig


logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, eq=False)
class ResolvedElement:
    """An opaque element ref resolved inside one specific Document."""

    ref: str


class Document:
    """A selected browser document with DOM and input routing kept together.

    Playwright exposes DOM operations on ``Frame`` but mouse and keyboard input
    on the owning ``Page``. Browser tools should not need to remember that
    distinction. ``Document`` keeps both handles private and exposes the
    document-level operations used by browser tools.

    It is intentionally a short-lived value owned by ``Tab`` rather than a
    second source of mutable tab state. Its object identity is the document
    identity: when navigation or embedded-document selection changes, the Tab
    replaces this object.
    """

    def __init__(
        self,
        *,
        frame: PlaywrightFrame,
        page: Page,
        human: BrowserHumanConfig,
    ) -> None:
        """Bind the selected DOM frame to its owning physical-input page."""
        self._frame = frame
        self._page = page
        self._human = human
        self._locators: dict[ResolvedElement, Locator] = {}

    async def evaluate(
        self,
        expression: str,
        arg: object = NO_ARGUMENT,
    ) -> object:
        """Evaluate JavaScript in this document's DOM context."""
        return await evaluate_frame(self._frame, expression, arg)

    async def content(self) -> str:
        """Return this document's HTML, including shadow content and assigned slots."""
        html = await self.evaluate(CONTENT_HTML_JS)
        if not isinstance(html, str):
            raise BrowserToolError("the page returned no HTML")
        return html

    async def resolve_ref(self, ref: str, *, tool_name: str) -> ResolvedElement:
        """Resolve one agent-visible numeric ref inside this document.

        Args:
            ref: Numeric ref returned by ``browse_page()``.
            tool_name: Agent tool name used in errors.

        Returns:
            The unique element carrying that ref.

        Raises:
            BrowserToolError: If the ref is invalid, stale, or ambiguous.
        """
        clean = ref.strip()
        if not clean or not clean.isdecimal():
            raise BrowserToolError(
                "value must be a numeric ref from browse_page()",
                tool=tool_name,
            )

        ref_number = int(clean)
        selector = f'[data-ct-ref="{ref_number}"]'
        locator = self._frame.locator(selector)
        try:
            count = await locator.count()
        except PlaywrightError as exc:
            logger.debug("Ref lookup failed for %s: %s", ref_number, exc)
            raise BrowserToolError(
                f"Unable to resolve ref {ref_number}. Call browse_page() for fresh refs.",
                tool=tool_name,
            ) from exc

        if count == 0:
            raise BrowserToolError(
                f"Ref {ref_number} not found. The document may have changed; call browse_page() for fresh refs.",
                tool=tool_name,
            )
        if count > 1:
            raise BrowserToolError(
                f"Ref {ref_number} matched {count} elements. Call browse_page() to rebuild the document refs.",
                tool=tool_name,
            )
        element = ResolvedElement(ref=str(ref_number))
        self._locators[element] = locator.first
        return element

    def _locator_for(self, element: ResolvedElement) -> Locator:
        """Return an element's locator after checking document ownership."""
        locator = self._locators.get(element)
        if locator is None:
            raise BrowserToolError(
                f"Ref {element.ref} belongs to a document that is no longer selected. "
                "Call browse_page() for fresh refs.",
                tool="browser",
            )
        return locator

    async def click(self, element: ResolvedElement) -> None:
        """Click an element using physical pointer input."""
        from browser._core._input import human_click

        await human_click(self._page, self._locator_for(element), frame=self._frame, human=self._human)

    async def press_and_hold(self, element: ResolvedElement, *, duration_ms: int) -> None:
        """Hold physical pointer input on an element for a duration."""
        from browser._core._input import human_press_and_hold

        await human_press_and_hold(
            self._page,
            self._locator_for(element),
            duration_ms=duration_ms,
            frame=self._frame,
            human=self._human,
        )

    async def drag(self, source: ResolvedElement, target: ResolvedElement) -> None:
        """Drag between two elements using physical pointer input."""
        from browser._core._input import human_drag

        await human_drag(
            self._page,
            self._locator_for(source),
            target_locator=self._locator_for(target),
            source_frame=self._frame,
            target_frame=self._frame,
            human=self._human,
        )

    async def type_text(
        self,
        element: ResolvedElement,
        text: str,
        *,
        clear_existing: bool = True,
    ) -> None:
        """Type text with physical keyboard input."""
        from browser._core._input import human_type

        await human_type(
            self._page,
            self._locator_for(element),
            text,
            clear_existing=clear_existing,
            human=self._human,
        )

    async def fill_field(self, element: ResolvedElement, value: str) -> None:
        """Validate an editable element, focus it, and replace its value."""
        locator = self._locator_for(element)
        tag_name = ""
        input_type = ""
        is_contenteditable = False
        try:
            metadata = await self.evaluate(
                """ref => {
                const find = root => {
                    const match = root.querySelector(`[data-ct-ref="${ref}"]`);
                    if (match) return match;
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) {
                            const nested = find(el.shadowRoot);
                            if (nested) return nested;
                        }
                    }
                    return null;
                };
                const el = find(document);
                return el ? {
                    tag: el.tagName.toLowerCase(),
                    type: (el.getAttribute('type') || 'text').toLowerCase(),
                    editable: el.isContentEditable,
                } : null;
            }""",
                element.ref,
            )
            if isinstance(metadata, dict):
                tag_name = metadata["tag"]
                input_type = metadata["type"]
                is_contenteditable = metadata["editable"]
        except PlaywrightError as exc:  # pragma: no cover - best-effort metadata
            logger.debug("Failed to inspect ref %s for fill_field: %s", element.ref, exc)

        if tag_name not in {"input", "textarea"} and not is_contenteditable:
            raise BrowserToolError(
                "fill_field only supports input, textarea, and contenteditable elements",
                tool="fill_field",
                details={"ref": element.ref},
            )

        unsupported_inputs = {
            "checkbox",
            "radio",
            "submit",
            "button",
            "image",
            "file",
            "hidden",
        }
        if tag_name == "input" and input_type in unsupported_inputs:
            raise BrowserToolError(
                f"Input type '{input_type}' is not supported by fill_field.",
                tool="fill_field",
                details={"ref": element.ref},
            )

        try:
            await self.click(element)
        except PlaywrightError:
            await locator.click(force=True, timeout=5000)
        await self.type_text(element, value, clear_existing=True)

    async def select_option(
        self,
        element: ResolvedElement,
        value: str,
        *,
        wait_after_select_ms: int | None = None,
    ) -> None:
        """Choose a native select option while keeping Playwright details private."""
        locator = self._locator_for(element)
        options = [option.strip() for option in await locator.locator("option").all_text_contents()]
        try:
            target_index = options.index(value)
        except ValueError as exc:
            raise BrowserToolError(
                f"Option '{value}' not found in dropdown. Available options: {options}",
                tool="select_option",
                details={"ref": element.ref},
            ) from exc

        # Playwright selects and dispatches input/change as one operation, so
        # navigation cannot strand post-selection verification on an old handle.
        await locator.select_option(index=target_index, timeout=5000)

        if wait_after_select_ms:
            await asyncio.sleep(wait_after_select_ms / 1000)

    async def screenshot(self, element: ResolvedElement) -> bytes:
        """Capture the element represented by one agent ref."""
        return await self._locator_for(element).screenshot(type="png")

    async def type_focused(self, text: str) -> None:
        """Type text into the currently focused control."""
        from browser._core._input import human_type_text

        await human_type_text(self._page, text, human=self._human)

    async def press_keys(self, keys: list[str]) -> None:
        """Press keyboard keys or modifier chords in order."""
        from browser._core._input import human_press_keys

        await human_press_keys(self._page, keys)

    async def scroll(self, direction: str, amount: int | None = None) -> ScrollOutcome:
        """Scroll this document using its DOM and owning physical pointer."""
        return await human_scroll(self._frame, self._page, direction=direction, amount=amount, human=self._human)

    async def click_at(self, bounds: tuple[float, float, float, float]) -> None:
        """Click inside document-relative bounds."""
        from browser._core._input import human_click_at

        await human_click_at(self._page, *bounds, human=self._human)

    async def double_click_at(self, bounds: tuple[float, float, float, float]) -> None:
        """Double-click inside document-relative bounds."""
        from browser._core._input import human_double_click_at

        await human_double_click_at(self._page, *bounds, human=self._human)

    async def right_click_at(self, bounds: tuple[float, float, float, float]) -> None:
        """Right-click inside document-relative bounds."""
        from browser._core._input import human_right_click_at

        await human_right_click_at(self._page, *bounds, human=self._human)

    async def drag_at(
        self,
        source_bounds: tuple[float, float, float, float],
        target_bounds: tuple[float, float, float, float],
    ) -> None:
        """Drag between two document-relative bounding boxes."""
        from browser._core._input import human_drag_at

        await human_drag_at(self._page, *source_bounds, *target_bounds, human=self._human)

    async def settle(self, waits: BrowserWaitConfig) -> SettleTimings:
        """Wait for this document to become stable enough to inspect."""
        from browser._core._settling import settle_frame

        return await settle_frame(self._frame, waits=waits)


__all__ = ["Document", "ResolvedElement"]
