"""Google Calendar verbs through the broker process against a local Calendar fake."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.brokers.fake_google import google

EVENTS = "/calendar/v3/calendars/primary/events"
TIMED = {"calendar_ref": "primary", "summary": "Weekly sync",
         "start": "2026-07-16T09:00:00-05:00", "end": "2026-07-16T09:30:00-05:00"}
OCCURRENCE = {
    "id": "occurrence-123", "recurringEventId": "series-456", "summary": "Weekly sync",
    "start": {"dateTime": "2026-05-05T10:00:00Z"}, "end": {"dateTime": "2026-05-05T11:00:00Z"},
}


def without_refs(event: dict) -> dict:
    return {key: value for key, value in event.items() if key not in ("event_ref", "series_ref")}


async def test_create_recurring_event_sends_rrule_time_zone_and_invites(tmp_path: Path) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        response = await broker.call("calendar.events.create", {
            **TIMED, "attendees": ["guest@example.com"],
            "recurrence_rule": "RRULE:FREQ=WEEKLY;BYDAY=MO,WE;COUNT=4", "time_zone": " America/Chicago ",
        })
    call, = fake.calls_to("POST", EVENTS)
    assert call.query["sendUpdates"] == "all"
    assert call.body["recurrence"] == ["RRULE:FREQ=WEEKLY;COUNT=4;BYDAY=MO,WE"]
    assert call.body["start"] == {"dateTime": TIMED["start"], "timeZone": "America/Chicago"}
    assert call.body["attendees"] == [{"email": "guest@example.com"}]
    event = response["result"]["event"]
    assert event["summary"] == "Weekly sync"
    assert event["is_recurring"] is True
    assert event["series_ref"]


@pytest.mark.parametrize("extra,message", [
    ({"recurrence_rule": "FREQ=WEEKLY;COUNT=4"}, "time_zone is required"),
    ({"recurrence_rule": "COUNT=4", "time_zone": "America/Chicago"}, "recurrence_rule"),
    ({"recurrence_rule": "FREQ=NOPE", "time_zone": "America/Chicago"}, "recurrence_rule"),
    ({"recurrence_rule": "FREQ=WEEKLY\nSUMMARY:x", "time_zone": "America/Chicago"}, "recurrence_rule"),
    ({"recurrence_rule": "FREQ=WEEKLY", "time_zone": "Central Time"}, "IANA"),
])
async def test_invalid_recurrence_is_rejected_before_any_insert(tmp_path: Path, extra: dict, message: str) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        response = await broker.call("calendar.events.create", {**TIMED, **extra})
    assert response["error"]["code"] == "BAD_REQUEST"
    assert message in response["error"]["message"]
    assert fake.calls_to("POST", EVENTS) == []


async def test_search_uses_the_native_query_over_expanded_occurrences(tmp_path: Path) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        fake.events += [{"id": "dentist-1", "summary": "Dentist appointment"}, {"id": "gym", "summary": "Gym"}]
        response = await broker.call("calendar.events.search", {
            "calendar_ref": "primary", "query": "  dentist  ", "days_forward": 730, "days_back": 30, "limit": 20,
        })
    call, = fake.calls_to("GET", EVENTS)
    assert call.query["q"] == "dentist"
    assert call.query["singleEvents"] == "true"
    assert call.query["orderBy"] == "startTime"
    assert call.query["maxResults"] == "20"
    result = response["result"]
    assert [event["summary"] for event in result["events"]] == ["Dentist appointment"]
    assert result["calendar_name"] == "Work"


async def test_blank_search_is_rejected_before_any_request(tmp_path: Path) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        response = await broker.call("calendar.events.search", {"calendar_ref": "primary", "query": "   "})
    assert response["error"]["code"] == "BAD_REQUEST"
    assert "query must not be empty" in response["error"]["message"]
    assert fake.calls_to("GET", EVENTS) == []


async def test_listed_events_are_flattened(tmp_path: Path) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        fake.events += [
            {"id": "timed", "summary": "Standup", "location": "Zoom",
             "start": {"dateTime": "2026-05-05T09:00:00-04:00", "timeZone": "America/New_York"},
             "end": {"dateTime": "2026-05-05T09:15:00-04:00", "timeZone": "America/New_York"}},
            {"id": "all-day", "summary": "Company Holiday", "start": {"date": "2026-05-25"}, "end": {"date": "2026-05-26"}},
            {"id": "minimal"},
            {"id": "both", "summary": "Edge case",
             "start": {"dateTime": "2026-05-05T10:00:00Z", "date": "2026-05-05"},
             "end": {"dateTime": "2026-05-05T11:00:00Z", "date": "2026-05-05"}},
        ]
        events = (await broker.call("calendar.events.list", {"calendar_ref": "primary"}))["result"]["events"]
    assert all(event["event_ref"] and "series_ref" not in event for event in events)
    assert [without_refs(event) for event in events] == [
        {"summary": "Standup", "start": "2026-05-05T09:00:00-04:00", "end": "2026-05-05T09:15:00-04:00",
         "location": "Zoom", "description": "", "is_recurring": False},
        {"summary": "Company Holiday", "start": "2026-05-25", "end": "2026-05-26",
         "location": "", "description": "", "is_recurring": False},
        {"summary": "", "start": "", "end": "", "location": "", "description": "", "is_recurring": False},
        {"summary": "Edge case", "start": "2026-05-05T10:00:00Z", "end": "2026-05-05T11:00:00Z",
         "location": "", "description": "", "is_recurring": False},
    ]


async def test_occurrence_refs_route_to_the_occurrence_and_the_series(tmp_path: Path) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        fake.events.append(OCCURRENCE)
        event, = (await broker.call("calendar.events.list", {"calendar_ref": "work@example.com"}))["result"]["events"]
        await broker.call("calendar.events.update", {"event_ref": event["event_ref"], "summary": "Moved"})
        await broker.call("calendar.events.delete", {"event_ref": event["event_ref"]})
        series = await broker.call("calendar.series.update", {
            "series_ref": event["series_ref"], "recurrence_rule": "FREQ=WEEKLY;COUNT=8", "time_zone": "America/Chicago",
        })
        await broker.call("calendar.series.delete", {"series_ref": event["series_ref"]})
    assert event["is_recurring"] is True
    occurrence_path = "/calendar/v3/calendars/work@example.com/events/occurrence-123"
    series_path = "/calendar/v3/calendars/work@example.com/events/series-456"
    occurrence_patch, = fake.calls_to("PATCH", occurrence_path)
    assert occurrence_patch.body == {"summary": "Moved"}
    assert fake.calls_to("DELETE", occurrence_path)[0].query["sendUpdates"] == "all"
    series_patch, = fake.calls_to("PATCH", series_path)
    assert series_patch.query["sendUpdates"] == "all"
    assert series_patch.body["recurrence"] == ["RRULE:FREQ=WEEKLY;COUNT=8"]
    assert series["result"]["series_ref"] == event["series_ref"]
    assert fake.calls_to("DELETE", series_path)[0].query["sendUpdates"] == "all"


async def test_malformed_and_mismatched_refs_are_rejected(tmp_path: Path) -> None:
    async with google(tmp_path, "calendar") as (fake, broker):
        fake.events.append(OCCURRENCE)
        event, = (await broker.call("calendar.events.list", {"calendar_ref": "primary"}))["result"]["events"]
        responses = [
            await broker.call("calendar.events.update", {"event_ref": "event-123", "summary": "x"}),
            await broker.call("calendar.events.update", {"event_ref": "calref1_not-base64", "summary": "x"}),
            await broker.call("calendar.events.delete", {"event_ref": event["series_ref"]}),
            await broker.call("calendar.series.delete", {"series_ref": event["event_ref"]}),
        ]
    assert [response["error"]["code"] for response in responses] == ["BAD_REQUEST"] * 4
    assert [response["error"]["message"] for response in responses] == [
        "invalid event_ref", "invalid event_ref", "invalid event_ref", "invalid series_ref",
    ]
    assert not [call for call in fake.calls if call.method in ("PATCH", "DELETE")]
