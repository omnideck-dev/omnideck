"""E2E tests for the routine detail panel's "Next" run time.

The browser runs in America/Chicago while the routines run in other zones, so a
panel that guessed from the browser clock (the old behavior) would be wrong.
"""

import re
from datetime import datetime, timezone

import pytest
from playwright.sync_api import Page, expect

from tests.e2e._helpers import container_exec
from tests.e2e.conftest import BASE_URL
from tests.e2e.pages import RoutinesView

ANNUAL = "E2E next-run annual routine"
DAILY = "E2E next-run daily routine"
IMPOSSIBLE = "E2E next-run february 31st routine"
DESCRIPTIONS = (ANNUAL, DAILY, IMPOSSIBLE)


@pytest.fixture(scope="session")
def browser_context_args():
    return {
        "base_url": BASE_URL,
        "extra_http_headers": {"X-Requested-With": "XMLHttpRequest"},
        "timezone_id": "America/Chicago",
    }


def _seed(description: str, cron: str, tz: str) -> str:
    return container_exec(
        "from tasks import get_store\n"
        "s = get_store()\n"
        f"g = s.create_routine({description!r}, cron={cron!r}, timezone={tz!r}, auto_run=False)\n"
        "s.create_task(g.id, 'noop task', 'noop')\n"
        "print(g.id)\n"
    )


@pytest.fixture
def routines_seeded(page: Page):
    for routine in page.request.get("/api/routines").json().get("routines", []):
        if routine["description"] in DESCRIPTIONS:
            page.request.delete(f"/api/routines/{routine['id']}", fail_on_status_code=False)
    ids = {
        ANNUAL: _seed(ANNUAL, "0 0 1 1 *", "UTC"),
        DAILY: _seed(DAILY, "0 9 * * *", "America/Los_Angeles"),
        IMPOSSIBLE: _seed(IMPOSSIBLE, "0 0 31 2 *", "UTC"),
    }
    yield ids
    for routine_id in ids.values():
        page.request.delete(f"/api/routines/{routine_id}", fail_on_status_code=False)


def _next_run_from_api(page: Page, routine_id: str) -> str | None:
    return page.request.get(f"/api/routines/{routine_id}").json()["routine"]["next_run_at"]


def test_annual_routine_shows_days_until_the_real_next_run(page: Page, routines_seeded):
    routines = RoutinesView(page).goto()
    routines.select_by_name(ANNUAL)

    now = datetime.now(timezone.utc)
    next_january = datetime(now.year + 1, 1, 1, tzinfo=timezone.utc)
    expected_days = (next_january - now).days

    label = page.get_by_text(re.compile(r"^Next:"))
    expect(label).to_be_visible()
    text = label.inner_text()
    # The old guess read the daily clock time ("in 12h 18m"); the real run is months away.
    assert re.fullmatch(r"Next: in \d+d", text), text
    shown_days = int(re.search(r"(\d+)d", text).group(1))
    assert abs(shown_days - expected_days) <= 1, (text, expected_days)

    saved = page.request.get(f"/api/routines/{routines_seeded[ANNUAL]}").json()["routine"]
    assert (saved["cron"], saved["timezone"]) == ("0 0 1 1 *", "UTC")
    assert datetime.fromisoformat(saved["next_run_at"]) == next_january
    # The exact occurrence on screen is the one that saved schedule produces.
    title = label.get_attribute("title")
    assert f"Jan 1, {next_january.year}, 12:00" in title and "UTC" in title, title


def test_next_run_tooltip_names_the_exact_time_in_the_routine_timezone(page: Page, routines_seeded):
    routines = RoutinesView(page).goto()
    routines.select_by_name(ANNUAL)

    title = page.get_by_text(re.compile(r"^Next:")).get_attribute("title")
    next_year = str(datetime.now(timezone.utc).year + 1)
    assert next_year in title and "UTC" in title, title


def test_daily_routine_follows_its_own_timezone_not_the_browser(page: Page, routines_seeded):
    api_next = datetime.fromisoformat(_next_run_from_api(page, routines_seeded[DAILY]))
    from zoneinfo import ZoneInfo

    local = api_next.astimezone(ZoneInfo("America/Los_Angeles"))
    assert (local.hour, local.minute) == (9, 0)

    routines = RoutinesView(page).goto()
    routines.select_by_name(DAILY)
    expect(page.get_by_text(re.compile(r"^Next: in "))).to_be_visible()


def test_impossible_date_routine_does_not_break_the_routine_list(page: Page, routines_seeded):
    response = page.request.get("/api/routines")
    assert response.status == 200
    by_description = {r["description"]: r for r in response.json()["routines"]}
    assert by_description[IMPOSSIBLE]["next_run_at"] is None
    assert by_description[ANNUAL]["next_run_at"] is not None

    routines = RoutinesView(page).goto()
    routines.select_by_name(IMPOSSIBLE)
    expect(page.get_by_text(IMPOSSIBLE).first).to_be_visible()
    expect(page.get_by_text(re.compile(r"^Next:"))).to_have_count(0)


def test_paused_routine_hides_the_next_run_and_resume_brings_it_back(page: Page, routines_seeded):
    routines = RoutinesView(page).goto()
    routines.select_by_name(ANNUAL)
    expect(page.get_by_text(re.compile(r"^Next:"))).to_be_visible()

    routines.pause_button().click()
    expect(routines.status_label()).to_contain_text("PAUSED", timeout=10_000)
    # The list refreshes every few seconds, so allow a poll cycle.
    expect(page.get_by_text(re.compile(r"^Next:"))).to_have_count(0, timeout=15_000)

    routines.resume_button().click()
    expect(routines.status_label()).to_contain_text("ACTIVE", timeout=10_000)
    expect(page.get_by_text(re.compile(r"^Next:"))).to_be_visible(timeout=15_000)
