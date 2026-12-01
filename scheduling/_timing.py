"""Cron evaluation for recurring routines."""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, available_timezones

from croniter import CroniterError, croniter


def cron_has_fired_since(cron_expr: str, anchor: str, tz_name: str = "UTC", *, now: datetime) -> bool:
    """Return True if the cron expression has fired since the anchor time.

    Args:
        cron_expr: A standard cron expression (e.g. ``"0 */2 * * *"``).
        anchor: ISO 8601 UTC timestamp to check from.
        now: Explicit scheduling clock instant.
        tz_name: IANA timezone name (e.g., "America/Chicago", "UTC").

    Returns:
        True if the next fire time after *anchor* is in the past.
    """
    # Validate and get timezone
    tz = ZoneInfo(tz_name) if tz_name in available_timezones() else ZoneInfo("UTC")
    
    # Parse anchor as UTC, then convert to target timezone
    anchor_dt = datetime.fromisoformat(anchor)
    if anchor_dt.tzinfo is None:
        anchor_dt = anchor_dt.replace(tzinfo=timezone.utc)
    anchor_local = anchor_dt.astimezone(tz)
    
    # Evaluate cron in local timezone
    cron = croniter(cron_expr, anchor_local)
    next_fire = cron.get_next(datetime)
    
    # Ensure next_fire has timezone info
    if next_fire.tzinfo is None:
        next_fire = next_fire.replace(tzinfo=tz)
    
    # Convert back to UTC for comparison
    next_fire_utc = next_fire.astimezone(timezone.utc)
    
    return next_fire_utc <= now


def next_cron_fire(cron_expr: str, tz_name: str = "UTC", *, now: datetime) -> datetime | None:
    """Return the first instant after ``now`` at which the cron expression fires.

    The expression is evaluated in ``tz_name`` (an unknown zone falls back to
    UTC), so day, month and weekday fields follow that zone's calendar.

    Args:
        cron_expr: A standard five-field cron expression.
        tz_name: IANA timezone name (e.g., "America/Chicago", "UTC").
        now: Explicit clock instant. A naive value is read as UTC.

    Returns:
        The next fire time as an aware UTC datetime, or None when the
        expression is not valid cron or can never fire.
    """
    if not croniter.is_valid(cron_expr):
        return None
    tz = ZoneInfo(tz_name) if tz_name in available_timezones() else ZoneInfo("UTC")
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        next_fire = croniter(cron_expr, now.astimezone(tz)).get_next(datetime)
    except CroniterError:
        # Valid syntax that can never match, such as February 31st.
        return None
    if next_fire.tzinfo is None:
        next_fire = next_fire.replace(tzinfo=tz)
    return next_fire.astimezone(timezone.utc)


__all__ = ["cron_has_fired_since", "next_cron_fire"]
