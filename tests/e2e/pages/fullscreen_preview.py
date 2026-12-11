"""POM for a view maximized by the desktop layout manager."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect


class FullscreenPreview:
    """A stable view host promoted over the split layout."""

    def __init__(self, page: Page):
        self.page = page

    @property
    def root(self) -> Locator:
        return self.page.locator("[data-view-id][data-maximized='true']")

    def close_with_escape(self) -> None:
        self.page.keyboard.press("Escape")
        expect(self.root).to_be_hidden()

    def back(self) -> None:
        self.root.locator("[data-testid^='restore-view-']").click()
        expect(self.root).to_be_hidden()
