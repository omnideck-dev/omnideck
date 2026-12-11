"""The email broker's CalDAV calendar verbs against a local CalDAV fake."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from icalendar import Calendar as ICalendar
from icalendar import Event as ICalendarEvent

from tests.catalog_entries import OPERATIONS_BY_GROUP
from tests.integration.broker_runtime.broker_process import BrokerProcess, running_broker
from tests.integration.brokers.fake_caldav import FakeCalDav, fake_caldav
from tests.integration.brokers.fake_google import google
from tests.integration.integrations.fixtures.fake_email import FakeEmail, certificate_file

MODULE = "brokers._email_broker"
UID = "event-123"
TIMED = {"summary": "Project review", "start": "2026-07-15T09:00:00-05:00", "end": "2026-07-15T10:00:00-05:00"}


@dataclass
class Calendar:
    dav: FakeCalDav
    broker: BrokerProcess
    url: str

    async def call(self, verb: str, args: dict | None = None) -> dict:
        return await self.broker.call(verb, args)

    async def events(self, query: str | None = None) -> list[dict]:
        args = {"calendar_ref": self.url, "days_forward": 60, "days_back": 1}
        if query is None:
            response = await self.call("calendar.events.list", args)
        else:
            response = await self.call("calendar.events.search", {**args, "query": query})
        return response["result"]["events"]

    def stored(self, uid: str = UID) -> list[ICalendarEvent]:
        resource = self.dav.resource("home", uid)
        assert resource is not None
        return list(resource.walk("VEVENT"))

    def writes(self) -> list[str]:
        return [call.method for call in self.dav.calls if call.method in ("PUT", "DELETE")]


@asynccontextmanager
async def calendar(tmp_path: Path) -> AsyncIterator[Calendar]:
    mail = FakeEmail()
    await mail.start()
    try:
        async with fake_caldav() as dav:
            dav.user, dav.password = mail.user, mail.password
            url = dav.add_calendar("home", "Home")
            async with running_broker(MODULE, tmp_path, grants=OPERATIONS_BY_GROUP["calendar"], env={
                "IMAP_HOST": mail.imap_host, "IMAP_PORT": str(mail.imap_port),
                "SSL_CERT_FILE": str(certificate_file()),
                "EMAIL_USER": mail.user, "EMAIL_PASS": mail.password,
                "ATTACHMENTS_DIR": str(tmp_path / "attachments"), "CALDAV_URL": f"{dav.base_url}/dav/",
            }) as broker:
                yield Calendar(dav, broker, url)
    finally:
        await mail.stop()


def soon(days: int = 2, hour: int = 15) -> datetime:
    return (datetime.now(UTC) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def seed(
    cal: Calendar, *, uid: str = UID, summary: str = "Project review", start: datetime | None = None,
    end: bool = True, weekly: bool = False, description: str = "",
) -> None:
    dtstart = start or soon()
    event = ICalendarEvent()
    event.add("uid", uid)
    event.add("dtstamp", datetime.now(UTC))
    event.add("summary", summary)
    event.add("dtstart", dtstart)
    if end:
        event.add("dtend", dtstart + timedelta(hours=1))
    if description:
        event.add("description", description)
    if weekly:
        event.add("rrule", {"freq": "weekly", "count": 4})
    resource = ICalendar()
    resource.add("prodid", "-//test//EN")
    resource.add("version", "2.0")
    resource.add_component(event)
    cal.dav.put("home", uid, resource.to_ical())


def attendees(component: ICalendarEvent) -> list:
    value = component.get("attendee")
    return value if isinstance(value, list) else [value]


async def test_calendars_are_listed_with_display_names(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        response = await cal.call("calendar.calendars.list")
    assert response["result"] == {"calendars": [{"name": "Home", "calendar_ref": cal.url}]}


async def test_search_queries_each_text_field_and_deduplicates_hits(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal, summary="Dentist appointment", description="Dentist visit")
        seed(cal, uid="other", summary="Gym")
        events = await cal.events("  Dentist  ")
    assert [event["summary"] for event in events] == ["Dentist appointment"]
    reports = cal.dav.reports()
    assert len(reports) == 3
    for field, report in zip(("SUMMARY", "DESCRIPTION", "LOCATION"), reports, strict=True):
        assert f'prop-filter name="{field}"' in report


async def test_blank_search_is_rejected_before_any_report(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        response = await cal.call("calendar.events.search", {"calendar_ref": cal.url, "query": "  "})
    assert response["error"]["code"] == "BAD_REQUEST"
    assert "query must not be empty" in response["error"]["message"]
    assert cal.dav.reports() == []


async def test_create_event_stores_a_vevent_with_invited_attendees(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        response = await cal.call("calendar.events.create", {
            "calendar_ref": cal.url, **TIMED, "description": "Review the release", "location": "Room 4",
            "attendees": ["alice@example.com", "mailto:bob@example.com"],
        })
        uid, = cal.dav.calendars["home"].resources
        component, = cal.stored(uid.removesuffix(".ics"))
    event = response["result"]["event"]
    assert {key: event[key] for key in ("summary", "start", "end", "location", "description", "is_recurring")} == {
        "summary": "Project review", "start": "2026-07-15T14:00:00+00:00", "end": "2026-07-15T15:00:00+00:00",
        "location": "Room 4", "description": "Review the release", "is_recurring": False,
    }
    assert "series_ref" not in event
    assert [str(value) for value in attendees(component)] == ["mailto:alice@example.com", "mailto:bob@example.com"]
    assert all(value.params["RSVP"] == "TRUE" for value in attendees(component))
    payload = component.to_ical()
    assert b"DTSTART:20260715T140000Z" in payload
    assert b"DTEND:20260715T150000Z" in payload


async def test_create_recurring_event_emits_rrule_time_zone_and_invites(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        response = await cal.call("calendar.events.create", {
            "calendar_ref": cal.url, "summary": "Weekly review",
            "start": "2026-07-16T09:00:00-05:00", "end": "2026-07-16T09:30:00-05:00",
            "attendees": ["guest@example.com"], "recurrence_rule": "RRULE:FREQ=WEEKLY;COUNT=4",
            "time_zone": "America/Chicago",
        })
        filename, = cal.dav.calendars["home"].resources
        payload = cal.dav.calendars["home"].resources[filename]
        component, = cal.stored(filename.removesuffix(".ics"))
    event = response["result"]["event"]
    assert event["is_recurring"] is True
    assert event["series_ref"]
    assert event["start"] == "2026-07-16T09:00:00-05:00"
    assert b"BEGIN:VTIMEZONE" in payload
    assert b"DTSTART;TZID=America/Chicago:20260716T090000" in payload
    assert b"RRULE:FREQ=WEEKLY;COUNT=4" in payload
    assert str(component["organizer"]) == f"mailto:{cal.dav.user}"
    attendee, = attendees(component)
    assert str(attendee) == "mailto:guest@example.com"
    assert attendee.params["RSVP"] == "TRUE"
    assert attendee.params["PARTSTAT"] == "NEEDS-ACTION"


@pytest.mark.parametrize("args,message", [
    ({**TIMED, "recurrence_rule": "FREQ=WEEKLY;COUNT=4"}, "time_zone is required"),
    ({**TIMED, "recurrence_rule": "COUNT=4", "time_zone": "America/Chicago"}, "recurrence_rule"),
    ({**TIMED, "recurrence_rule": "FREQ=WEEKLY", "time_zone": "Central Time"}, "IANA"),
    ({**TIMED, "start": TIMED["end"], "end": TIMED["start"]}, "end must be after start"),
    ({**TIMED, "start": "2026-07-15T09:00:00", "end": "2026-07-15T10:00:00"}, "start datetime must include a UTC offset"),
])
async def test_invalid_events_are_rejected_before_any_write(tmp_path: Path, args: dict, message: str) -> None:
    async with calendar(tmp_path) as cal:
        response = await cal.call("calendar.events.create", {"calendar_ref": cal.url, **args})
    assert response["error"]["code"] == "BAD_REQUEST"
    assert message in response["error"]["message"]
    assert cal.writes() == []


async def test_update_changes_only_supplied_fields(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        start = soon()
        seed(cal, start=start)
        event, = await cal.events()
        response = await cal.call("calendar.events.update", {
            "event_ref": event["event_ref"], "summary": "Updated review", "location": "Room 9",
            "attendees": ["alice@example.com"],
        })
        component, = cal.stored()
    updated = response["result"]["event"]
    assert (updated["summary"], updated["location"]) == ("Updated review", "Room 9")
    assert updated["start"] == start.isoformat()
    assert str(component["attendee"]) == "mailto:alice@example.com"
    assert cal.writes() == ["PUT"]


async def test_summary_update_keeps_an_event_without_an_end(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal, end=False)
        event, = await cal.events()
        response = await cal.call("calendar.events.update", {"event_ref": event["event_ref"], "summary": "Updated title"})
    updated = response["result"]["event"]
    assert (updated["summary"], updated["end"]) == ("Updated title", "")


async def test_delete_removes_the_resource(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal)
        event, = await cal.events()
        response = await cal.call("calendar.events.delete", {"event_ref": event["event_ref"]})
    assert response["result"] == {"deleted": True}
    assert cal.dav.calendars["home"].resources == {}


async def test_mutating_a_vanished_event_returns_not_found(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal)
        event, = await cal.events()
        cal.dav.calendars["home"].resources.clear()
        updated = await cal.call("calendar.events.update", {"event_ref": event["event_ref"], "summary": "Nope"})
        deleted = await cal.call("calendar.events.delete", {"event_ref": event["event_ref"]})
    for response in (updated, deleted):
        assert response["error"]["code"] == "NOT_FOUND"
        assert f"event not found: {UID}" in response["error"]["message"]


async def test_created_events_change_by_href_on_servers_that_reject_uid_reports(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        cal.dav.reject_uid_reports = True
        created = (await cal.call("calendar.events.create", {"calendar_ref": cal.url, **TIMED}))["result"]["event"]
        updated = await cal.call("calendar.events.update", {"event_ref": created["event_ref"], "summary": "Updated title"})
        deleted = await cal.call("calendar.events.delete", {"event_ref": created["event_ref"]})
    assert updated["result"]["event"]["summary"] == "Updated title"
    assert deleted["result"] == {"deleted": True}
    assert cal.dav.reports() == []
    assert cal.dav.calendars["home"].resources == {}


async def test_editing_one_occurrence_stores_an_exception(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        cal.dav.reject_uid_reports = True
        seed(cal, summary="Weekly review", weekly=True)
        occurrences = await cal.events()
        second = occurrences[1]
        new_start = datetime.fromisoformat(second["start"]) + timedelta(hours=2)
        response = await cal.call("calendar.events.update", {
            "event_ref": second["event_ref"], "summary": "One-off review",
            "start": new_start.isoformat(), "end": (new_start + timedelta(hours=1)).isoformat(),
        })
        master, exception = cal.stored()
        after = await cal.events()
    updated = response["result"]["event"]
    assert len(occurrences) == 4
    assert all(event["is_recurring"] and event["series_ref"] == second["series_ref"] for event in occurrences)
    assert str(master["summary"]) == "Weekly review"
    assert str(exception["summary"]) == "One-off review"
    assert exception["recurrence-id"].dt == datetime.fromisoformat(second["start"])
    assert (updated["summary"], updated["start"], updated["is_recurring"]) == (
        "One-off review", new_start.isoformat(), True,
    )
    assert [event["summary"] for event in after] == ["Weekly review", "One-off review", "Weekly review", "Weekly review"]


async def test_editing_an_occurrence_twice_replaces_its_exception(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal, summary="Weekly review", weekly=True)
        second = (await cal.events())[1]
        await cal.call("calendar.events.update", {"event_ref": second["event_ref"], "summary": "First edit"})
        response = await cal.call("calendar.events.update", {"event_ref": second["event_ref"], "location": "Room 9"})
        components = cal.stored()
    assert len(components) == 2
    assert str(components[1]["summary"]) == "First edit"
    assert str(components[1]["location"]) == "Room 9"
    assert response["result"]["event"]["location"] == "Room 9"


async def test_deleting_one_occurrence_excludes_it_and_keeps_the_series(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal, summary="Weekly review", weekly=True)
        second = (await cal.events())[1]
        response = await cal.call("calendar.events.delete", {"event_ref": second["event_ref"]})
        master, = cal.stored()
        after = await cal.events()
    assert response["result"] == {"deleted": True}
    assert master["exdate"].dts[0].dt == datetime.fromisoformat(second["start"])
    assert len(after) == 3
    assert second["start"] not in [event["start"] for event in after]
    assert cal.writes() == ["PUT"]


async def test_series_update_changes_the_master_and_series_delete_removes_it(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        seed(cal, summary="Weekly review", weekly=True)
        first = (await cal.events())[0]
        response = await cal.call("calendar.series.update", {
            "series_ref": first["series_ref"], "summary": "All reviews",
            "start": "2026-07-15T11:00:00-05:00", "end": "2026-07-15T12:00:00-05:00",
            "recurrence_rule": "FREQ=WEEKLY;COUNT=8", "time_zone": "America/Chicago",
        })
        payload = cal.dav.calendars["home"].resources[f"{UID}.ics"]
        deleted = await cal.call("calendar.series.delete", {"series_ref": first["series_ref"]})
    result = response["result"]
    assert result["series_ref"] == first["series_ref"]
    assert (result["event"]["summary"], result["event"]["start"]) == ("All reviews", "2026-07-15T11:00:00-05:00")
    assert b"RRULE:FREQ=WEEKLY;COUNT=8" in payload
    assert b"DTSTART;TZID=America/Chicago:20260715T110000" in payload
    assert b"BEGIN:VTIMEZONE" in payload
    assert deleted["result"] == {"deleted": True}
    assert cal.dav.calendars["home"].resources == {}
    assert cal.writes() == ["PUT", "DELETE"]


async def test_malformed_and_mismatched_refs_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "google").mkdir()
    async with google(tmp_path / "google", "calendar") as (fake, google_broker):
        fake.events.append({"id": "g-1", "summary": "Google event"})
        google_event, = (await google_broker.call("calendar.events.list", {"calendar_ref": "primary"}))["result"]["events"]
    async with calendar(tmp_path) as cal:
        seed(cal, weekly=True)
        event = (await cal.events())[0]
        responses = [
            await cal.call("calendar.events.update", {"event_ref": "event-123", "summary": "x"}),
            await cal.call("calendar.events.delete", {"event_ref": "calref1_not-base64"}),
            await cal.call("calendar.events.delete", {"event_ref": event["series_ref"]}),
            await cal.call("calendar.series.delete", {"series_ref": event["event_ref"]}),
            await cal.call("calendar.events.delete", {"event_ref": google_event["event_ref"]}),
        ]
    assert [response["error"]["code"] for response in responses] == ["BAD_REQUEST"] * 5
    assert [response["error"]["message"] for response in responses] == [
        "invalid event_ref", "invalid event_ref", "invalid event_ref", "invalid series_ref",
        "event_ref belongs to a different calendar provider",
    ]
    assert cal.writes() == []


async def test_a_dropped_connection_reconnects_and_retries_once(tmp_path: Path) -> None:
    async with calendar(tmp_path) as cal:
        before = len(cal.dav.calls)
        cal.dav.drop_next_request = True
        response = await cal.call("calendar.calendars.list")
    assert response["result"] == {"calendars": [{"name": "Home", "calendar_ref": cal.url}]}
    dropped, = cal.dav.dropped
    after = [(call.method, call.path) for call in cal.dav.calls[before:]]
    assert after[0] == ("PROPFIND", "/dav/")
    assert (dropped.method, dropped.path) in after[1:]
