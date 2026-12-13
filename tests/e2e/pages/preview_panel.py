"""POM for Browser, Terminal, and artifact views in the desktop."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect

from .file_preview import FilePreview


class PreviewTabGroup:
    """Workspace-resource and artifact conveniences over the generic desktop."""

    def __init__(self, page: Page):
        self.page = page
        self.file = FilePreview(page)

    @property
    def root(self) -> Locator:
        return self.page.get_by_test_id("desktop-tab-group-right")

    @property
    def split_handle(self) -> Locator:
        return self.page.get_by_role("separator", name="Resize tab groups")

    @property
    def tab_bar(self) -> Locator:
        return self.page.get_by_test_id("desktop-tab-group-right-tab-bar")

    @property
    def tabs(self) -> Locator:
        return self.tab_bar.get_by_role("tab")

    @property
    def terminal_tab(self) -> Locator:
        return self.page.get_by_test_id("view-tab-terminal")

    @property
    def browser_tab(self) -> Locator:
        return self.page.get_by_test_id("view-tab-browser")

    @property
    def file_tabs(self) -> Locator:
        """All artifact file tabs across both tab groups."""
        return self.page.locator(
            "[role='tab'][data-testid^='view-tab-artifact:']"
        )

    def file_tab(self, filename: str) -> Locator:
        return self.page.get_by_test_id(f"view-tab-artifact:{filename}")

    @property
    def content(self) -> Locator:
        return self.page.locator(
            "[data-view-id][data-tab-group-id='right'][data-visible='true']"
        )

    def select_tab(self, tab: Locator) -> "PreviewTabGroup":
        tab.click()
        expect(tab).to_have_attribute("aria-selected", "true")
        return self

    def close_first_tab(self) -> "PreviewTabGroup":
        tab = self.tabs.first
        view_key = (
            tab.get_attribute("data-testid") or ""
        ).removeprefix("view-tab-")
        tab.click(button="right")
        self.page.get_by_test_id(
            f"view-tab-menu-{view_key}"
        ).get_by_test_id("tab-context-action-close").click()
        expect(self.page.get_by_test_id(f"view-tab-{view_key}")).to_have_count(0)
        return self

    def close_all_tabs(self) -> "PreviewTabGroup":
        while self.tabs.count() > 0:
            self.close_first_tab()
        return self

    def open_file_tab_by_extension(self, ext: str) -> str:
        """Click the first file tab whose name ends with ext. Returns the filename."""
        tab = self.page.locator(
            f"[role='tab'][data-testid^='view-tab-artifact:'][data-testid$='{ext}']"
        ).first
        filename = (tab.get_attribute("data-testid") or "").removeprefix("view-tab-artifact:")
        self.select_tab(tab)
        return filename
