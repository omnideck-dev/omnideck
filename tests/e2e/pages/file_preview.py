"""POM for inline file-preview controls inside an active desktop view."""

from __future__ import annotations

from playwright.sync_api import Locator, Page, expect

from .fullscreen_preview import FullscreenPreview


class FilePreview:
    """Controls inside an active file view."""

    def __init__(self, page: Page):
        self.page = page

    @property
    def content(self) -> Locator:
        return self.page.locator(
            "[data-view-type='artifact-file'][data-visible='true']"
        )

    @property
    def editor(self) -> Locator:
        """The CodeMirror editable view shown in source mode."""
        return self.content.locator(".cm-content")

    @property
    def save_button(self) -> Locator:
        return self.content.get_by_test_id("file-save")

    def set_source(self, text: str) -> "FilePreview":
        """Replace the whole editor buffer with text (source mode)."""
        self.editor.click()
        self.page.keyboard.press("Control+a")
        self.page.keyboard.press("Delete")
        self.page.keyboard.type(text)
        return self

    def save(self) -> "FilePreview":
        self.save_button.click()
        expect(self.save_button).to_have_attribute("title", "Saved")
        return self

    @property
    def toggle(self) -> Locator:
        return self.content.get_by_test_id("file-view-toggle")

    @property
    def audio(self) -> Locator:
        return self.content.get_by_test_id("file-audio")

    @property
    def source_only(self) -> Locator:
        return self.content.get_by_test_id("file-view-source-only")

    def view_source(self) -> "FilePreview":
        self.content.get_by_test_id("file-view-source").click()
        expect(self.editor).to_be_visible()
        return self

    def view_preview(self) -> "FilePreview":
        self.content.get_by_test_id("file-view-preview").click()
        expect(self.editor).to_be_hidden()
        return self

    def open_fullscreen(self) -> FullscreenPreview:

        host = self.content
        host_testid = host.get_attribute("data-testid")
        assert host_testid
        view_key = host_testid.removeprefix("desktop-view-")
        tab_group_id = host.get_attribute("data-tab-group-id")
        if tab_group_id == "floating":
            host.get_by_test_id(f"maximize-view-{view_key}").click()
        else:
            self.page.get_by_test_id(f"view-tab-actions-{view_key}").click()
            self.page.get_by_test_id(f"maximize-view-{view_key}").click()
        fullscreen = FullscreenPreview(self.page)
        expect(fullscreen.root).to_be_visible()
        return fullscreen

    def download_button(self) -> Locator:
        return self.content.get_by_test_id("file-download")
