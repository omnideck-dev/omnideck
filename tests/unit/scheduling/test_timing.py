"""Next-fire evaluation for recurring routine schedules."""

from datetime import datetime, timezone

import pytest

from scheduling._timing import next_cron_fire


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def test_annual_schedule_fires_on_the_next_january_first() -> None:
    assert next_cron_fire("0 0 1 1 *", "UTC", now=utc(2026, 9, 7, 17, 0)) == utc(2027, 1, 1, 0, 0)


def test_day_of_month_and_month_fields_are_honored() -> None:
    assert next_cron_fire("30 8 15 6 *", "UTC", now=utc(2026, 9, 7)) == utc(2027, 6, 15, 8, 30)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # Friday evening: the next weekday slot is Monday morning.
        (utc(2026, 9, 11, 18, 0), utc(2026, 9, 14, 9, 0)),
        # Saturday: still Monday.
        (utc(2026, 9, 12, 12, 0), utc(2026, 9, 14, 9, 0)),
    ],
)
def test_weekday_range_skips_the_weekend(now: datetime, expected: datetime) -> None:
    assert next_cron_fire("0 9 * * 1-5", "UTC", now=now) == expected


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # Monday before the slot: it fires later the same day.
        (utc(2026, 9, 7, 8, 0), utc(2026, 9, 7, 8, 30)),
        # Monday after the slot: it waits a full week.
        (utc(2026, 9, 7, 9, 0), utc(2026, 9, 14, 8, 30)),
        # Midweek: the following Monday.
        (utc(2026, 9, 10, 12, 0), utc(2026, 9, 14, 8, 30)),
    ],
)
def test_weekly_schedule_fires_only_on_its_weekday(now: datetime, expected: datetime) -> None:
    assert next_cron_fire("30 8 * * 1", "UTC", now=now) == expected


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        # Before the 15th: later this month.
        (utc(2026, 9, 7), utc(2026, 9, 15, 9, 0)),
        # After the 15th's slot: next month.
        (utc(2026, 9, 15, 10, 0), utc(2026, 10, 15, 9, 0)),
        # After December's slot: January of the next year.
        (utc(2026, 12, 16), utc(2027, 1, 15, 9, 0)),
    ],
)
def test_monthly_schedule_fires_only_on_its_day_of_month(now: datetime, expected: datetime) -> None:
    assert next_cron_fire("0 9 15 * *", "UTC", now=now) == expected


def test_step_and_range_fields_are_supported() -> None:
    assert next_cron_fire("*/15 9-17 * * *", "UTC", now=utc(2026, 9, 7, 9, 7)) == utc(2026, 9, 7, 9, 15)
    assert next_cron_fire("*/15 9-17 * * *", "UTC", now=utc(2026, 9, 7, 17, 50)) == utc(2026, 9, 8, 9, 0)


def test_schedule_is_evaluated_in_the_routine_timezone() -> None:
    # 9 AM Chicago is 14:00 UTC in summer (CDT) and 15:00 UTC in winter (CST).
    assert next_cron_fire("0 9 * * *", "America/Chicago", now=utc(2026, 7, 1)) == utc(2026, 7, 1, 14, 0)
    assert next_cron_fire("0 9 * * *", "America/Chicago", now=utc(2026, 12, 1)) == utc(2026, 12, 1, 15, 0)


def test_calendar_fields_follow_the_routine_timezone() -> None:
    # Midnight on Jan 1 in Chicago is already 06:00 UTC, not midnight UTC.
    assert next_cron_fire("0 0 1 1 *", "America/Chicago", now=utc(2026, 9, 7)) == utc(2027, 1, 1, 6, 0)


def test_the_same_local_time_keeps_firing_across_a_daylight_saving_change() -> None:
    # US clocks move back on 2026-11-01, so 9 AM Chicago shifts from 14:00 to 15:00 UTC.
    before = next_cron_fire("0 9 * * *", "America/Chicago", now=utc(2026, 10, 31, 16, 0))
    after = next_cron_fire("0 9 * * *", "America/Chicago", now=utc(2026, 11, 1, 16, 0))
    assert before == utc(2026, 11, 1, 15, 0)
    assert after == utc(2026, 11, 2, 15, 0)


def test_the_same_local_time_keeps_firing_when_clocks_move_forward() -> None:
    # US clocks move forward on 2027-03-14, so 9 AM Chicago shifts from 15:00 to 14:00 UTC.
    before = next_cron_fire("0 9 * * *", "America/Chicago", now=utc(2027, 3, 12, 16, 0))
    after = next_cron_fire("0 9 * * *", "America/Chicago", now=utc(2027, 3, 13, 16, 0))
    assert before == utc(2027, 3, 13, 15, 0)
    assert after == utc(2027, 3, 14, 14, 0)


def test_a_fire_time_equal_to_now_is_not_the_next_fire() -> None:
    assert next_cron_fire("0 9 * * *", "UTC", now=utc(2026, 9, 7, 9, 0)) == utc(2026, 9, 8, 9, 0)


def test_unknown_timezone_falls_back_to_utc() -> None:
    assert next_cron_fire("0 9 * * *", "Not/AZone", now=utc(2026, 9, 7)) == utc(2026, 9, 7, 9, 0)


def test_naive_now_is_read_as_utc() -> None:
    assert next_cron_fire("0 9 * * *", "UTC", now=datetime(2026, 9, 7)) == utc(2026, 9, 7, 9, 0)


@pytest.mark.parametrize("cron", ["", "not a cron", "61 * * * *", "* * *"])
def test_invalid_cron_has_no_next_fire(cron: str) -> None:
    assert next_cron_fire(cron, "UTC", now=utc(2026, 9, 7)) is None


@pytest.mark.parametrize("cron", ["0 0 31 2 *", "0 0 30 2 *", "0 0 31 4 *"])
def test_valid_cron_that_can_never_fire_has_no_next_fire(cron: str) -> None:
    assert next_cron_fire(cron, "UTC", now=utc(2026, 9, 7)) is None


def test_leap_day_schedule_waits_for_the_next_leap_year() -> None:
    assert next_cron_fire("0 0 29 2 *", "UTC", now=utc(2026, 9, 7)) == utc(2028, 2, 29, 0, 0)
