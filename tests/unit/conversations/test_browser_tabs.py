"""Unit tests for the per-tab browser snapshot file (browser_tabs.json)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conversations import BrowserTabsWriter, ConversationFiles
from events import AgentEvent, UserMessagePayload
from tools import BrowserScreenshotPayload


@pytest.fixture()
def files(tmp_path: Path) -> ConversationFiles:
    return ConversationFiles(tmp_path)


def _shot(
    tab_id: int,
    url: str,
    screenshot: str = "png==",
    open_tab_ids: list[int] | None = None,
) -> AgentEvent:
    return AgentEvent(payload=BrowserScreenshotPayload(
        type="browser_screenshot", url=url, title=url, screenshot=screenshot,
        tab_id=tab_id, open_tab_ids=open_tab_ids,
    ), agent_id="root.a.1")


def _reconcile(open_tab_ids: list[int] | None) -> AgentEvent:
    """A screenshot-less event: a tab closed, so there's no page to capture."""
    return AgentEvent(payload=BrowserScreenshotPayload(
        type="browser_screenshot", url="", title="", screenshot=None,
        tab_id=None, open_tab_ids=open_tab_ids,
    ), agent_id="root.a.1")


def test_latest_snapshot_per_tab_wins(files: ConversationFiles) -> None:
    w = BrowserTabsWriter(files, "c1")
    w.handle_event(_shot(1, "https://a.example", "first"))
    w.handle_event(_shot(1, "https://b.example", "second"))
    w.handle_event(_shot(2, "https://c.example", "other-tab"))

    tabs = {t["tab_id"]: t for t in files.load_browser_tabs("c1")}
    assert set(tabs) == {"1", "2"}
    assert tabs["1"]["screenshot"] == "second"
    assert tabs["1"]["url"] == "https://b.example"
    assert tabs["2"]["screenshot"] == "other-tab"


def test_tabs_survive_across_writer_instances(files: ConversationFiles) -> None:
    """A new turn gets a fresh writer; earlier tabs must not be lost."""
    BrowserTabsWriter(files, "c1").handle_event(_shot(1, "https://a.example"))
    BrowserTabsWriter(files, "c1").handle_event(_shot(2, "https://b.example"))

    tabs = {t["tab_id"] for t in files.load_browser_tabs("c1")}
    assert tabs == {"1", "2"}


def test_non_screenshot_events_ignored(files: ConversationFiles) -> None:
    w = BrowserTabsWriter(files, "c1")
    w.handle_event(AgentEvent(payload=UserMessagePayload(type="user_message", content="x")))
    assert files.load_browser_tabs("c1") == []
    assert not (files.root / "c1" / "browser_tabs.json").exists()


def test_load_missing_or_corrupt_returns_empty(files: ConversationFiles) -> None:
    assert files.load_browser_tabs("nope") == []
    d = files.root / "bad"
    d.mkdir(parents=True)
    (d / "browser_tabs.json").write_text("{not json", encoding="utf-8")
    assert files.load_browser_tabs("bad") == []


def test_corrupt_file_resets_logs_once_and_heals(
    files: ConversationFiles, caplog: pytest.LogCaptureFixture,
) -> None:
    d = files.root / "c1"
    d.mkdir(parents=True)
    (d / "browser_tabs.json").write_text("{not json", encoding="utf-8")

    w = BrowserTabsWriter(files, "c1")
    with caplog.at_level("ERROR"):
        w.handle_event(_shot(1, "https://a.example"))
        w.handle_event(_shot(2, "https://b.example"))

    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1
    saved = json.loads((d / "browser_tabs.json").read_text(encoding="utf-8"))
    assert set(saved) == {"1", "2"}


def test_reconcile_prunes_closed_tab(files: ConversationFiles) -> None:
    """A reconcile-only event drops snapshots for tabs no longer open."""
    w = BrowserTabsWriter(files, "c1")
    w.handle_event(_shot(1, "https://a.example"))
    w.handle_event(_shot(2, "https://b.example"))
    w.handle_event(_reconcile(open_tab_ids=[1]))

    tabs = {t["tab_id"] for t in files.load_browser_tabs("c1")}
    assert tabs == {"1"}


def test_shot_with_open_set_prunes_others(files: ConversationFiles) -> None:
    """A screenshot event also reconciles: tabs absent from its open set are pruned."""
    w = BrowserTabsWriter(files, "c1")
    w.handle_event(_shot(1, "https://a.example"))
    w.handle_event(_shot(2, "https://b.example"))
    w.handle_event(_shot(3, "https://c.example", open_tab_ids=[3]))

    tabs = {t["tab_id"] for t in files.load_browser_tabs("c1")}
    assert tabs == {"3"}


def test_reconcile_without_open_set_is_noop(files: ConversationFiles) -> None:
    """Nothing to record and no open set to reconcile against writes no file."""
    BrowserTabsWriter(files, "c1").handle_event(_reconcile(open_tab_ids=None))

    assert files.load_browser_tabs("c1") == []
    assert not (files.root / "c1" / "browser_tabs.json").exists()


def test_saved_tab_keeps_its_agent_id(files: ConversationFiles) -> None:
    """The agent that captured a tab is stored with it, so a reloaded
    conversation can show each tab under the agent that opened it."""
    BrowserTabsWriter(files, "c1").handle_event(_shot(1, "https://a.example"))
    (tab,) = files.load_browser_tabs("c1")
    assert tab["agent_id"] == "root.a.1"


def test_tabs_stored_keyed_by_tab_id(files: ConversationFiles) -> None:
    """On disk the file is a map from tab id to that tab's snapshot."""
    BrowserTabsWriter(files, "c1").handle_event(_shot(1, "https://a.example"))
    stored = json.loads(
        (files.root / "c1" / "browser_tabs.json").read_text(encoding="utf-8"),
    )
    assert set(stored) == {"1"}
    assert stored["1"]["tab_id"] == "1"
