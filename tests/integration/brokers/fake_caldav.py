"""A local CalDAV server covering the subset the email broker's calendar verbs use.

It answers PROPFIND for principal and calendar discovery, calendar-query
REPORTs with time-range, text-match, and UID filters, and GET, PUT, and
DELETE on event resources. Matching resources are returned whole; the
client expands recurrences itself.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import recurring_ical_events
from aiohttp import BasicAuth, web
from aiohttp.test_utils import TestServer
from icalendar import Calendar as ICalendar
from lxml import etree

DAV = "DAV:"
CALDAV = "urn:ietf:params:xml:ns:caldav"
NSMAP = {"d": DAV, "c": CALDAV}
PRINCIPAL = "/dav/principal/"
HOME = "/dav/calendars/"


@dataclass
class Call:
    method: str
    path: str
    body: str


@dataclass
class Collection:
    name: str
    resources: dict[str, bytes] = field(default_factory=dict)


@dataclass
class FakeCalDav:
    """Calendars keyed by path segment; each resource is stored iCalendar text."""

    user: str = "larry@test.local"
    password: str = "secret"
    calendars: dict[str, Collection] = field(default_factory=dict)
    reject_uid_reports: bool = False
    drop_next_request: bool = False
    dropped: list[Call] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    base_url: str = ""

    def calendar_url(self, slug: str) -> str:
        return f"{self.base_url}{HOME}{slug}/"

    def add_calendar(self, slug: str, name: str) -> str:
        self.calendars[slug] = Collection(name)
        return self.calendar_url(slug)

    def put(self, slug: str, uid: str, ical: str | bytes) -> str:
        data = ical.encode() if isinstance(ical, str) else ical
        self.calendars[slug].resources[f"{uid}.ics"] = data
        return f"{self.calendar_url(slug)}{uid}.ics"

    def resource(self, slug: str, uid: str) -> ICalendar | None:
        data = self.calendars[slug].resources.get(f"{uid}.ics")
        return None if data is None else ICalendar.from_ical(data)

    def reports(self) -> list[str]:
        return [call.body for call in self.calls if call.method == "REPORT"]


def _el(tag: str, ns: str = DAV, text: str | None = None) -> etree._Element:
    element = etree.Element(f"{{{ns}}}{tag}", nsmap=NSMAP)
    if text is not None:
        element.text = text
    return element


def _href(text: str) -> etree._Element:
    href = _el("href")
    href.text = text
    return href


def _response(href: str, props: list[etree._Element]) -> etree._Element:
    response = _el("response")
    response.append(_href(href))
    propstat = etree.SubElement(response, f"{{{DAV}}}propstat")
    prop = etree.SubElement(propstat, f"{{{DAV}}}prop")
    for item in props:
        prop.append(item)
    etree.SubElement(propstat, f"{{{DAV}}}status").text = "HTTP/1.1 200 OK"
    return response


def _multistatus(responses: list[etree._Element]) -> web.Response:
    root = _el("multistatus")
    for response in responses:
        root.append(response)
    body = etree.tostring(root, xml_declaration=True, encoding="utf-8")
    return web.Response(status=207, body=body, content_type="application/xml", charset="utf-8")


def _resourcetype(*kinds: tuple[str, str]) -> etree._Element:
    element = _el("resourcetype")
    for ns, tag in kinds:
        element.append(_el(tag, ns))
    return element


def _wrapped(tag: str, ns: str, href: str) -> etree._Element:
    element = _el(tag, ns)
    element.append(_href(href))
    return element


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def _component_text(component: Any, name: str) -> str:
    value = component.get(name)
    return "" if value is None else str(value)


def _text_matches(text: str, value: str, collation: str) -> bool:
    if collation == "i;octet":
        return text in value
    return text.lower() in value.lower()


def _matches(calendar: ICalendar, filters: list[tuple[str, str, str]]) -> bool:
    return all(
        any(_text_matches(text, _component_text(event, name), collation) for event in calendar.walk("VEVENT"))
        for name, text, collation in filters
    )


def _in_range(calendar: ICalendar, start: datetime | None, end: datetime | None) -> bool:
    if start is None or end is None:
        return True
    return bool(recurring_ical_events.of(calendar).between(start, end))


def _app(fake: FakeCalDav) -> web.Application:
    @web.middleware
    async def record(request: web.Request, handler: Any) -> web.StreamResponse:
        body = await request.text()
        if fake.drop_next_request:
            fake.drop_next_request = False
            fake.dropped.append(Call(request.method, request.path, body))
            assert request.transport is not None
            request.transport.abort()
            raise web.HTTPServiceUnavailable
        fake.calls.append(Call(request.method, request.path, body))
        expected = BasicAuth(fake.user, fake.password).encode()
        if request.headers.get("Authorization") != expected:
            return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="fake"'})
        return await handler(request)

    def collection_props(slug: str) -> list[etree._Element]:
        return [
            _resourcetype((DAV, "collection"), (CALDAV, "calendar")),
            _el("displayname", text=fake.calendars[slug].name),
        ]

    async def propfind(request: web.Request) -> web.Response:
        path = request.path
        depth = request.headers.get("Depth", "0")
        common = [
            _wrapped("current-user-principal", DAV, PRINCIPAL),
            _wrapped("calendar-home-set", CALDAV, HOME),
        ]
        if path in ("/dav/", "/dav", PRINCIPAL):
            props = [*common, _resourcetype((DAV, "collection"), (DAV, "principal"))]
            address = _el("calendar-user-address-set", CALDAV)
            address.append(_href(f"mailto:{fake.user}"))
            props.append(address)
            return _multistatus([_response(path, props)])
        if path == HOME:
            responses = [_response(HOME, [*common, _resourcetype((DAV, "collection"))])]
            if depth != "0":
                responses += [_response(f"{HOME}{slug}/", collection_props(slug)) for slug in fake.calendars]
            return _multistatus(responses)
        slug = path.removeprefix(HOME).strip("/")
        if slug in fake.calendars:
            return _multistatus([_response(path, collection_props(slug))])
        return web.Response(status=404)

    async def report(request: web.Request) -> web.Response:
        slug = request.path.removeprefix(HOME).strip("/")
        if slug not in fake.calendars:
            return web.Response(status=404)
        root = etree.fromstring((await request.text()).encode())
        time_range = root.find(".//c:comp-filter[@name='VEVENT']/c:time-range", NSMAP)
        start = _parse_time(time_range.get("start")) if time_range is not None else None
        end = _parse_time(time_range.get("end")) if time_range is not None else None
        filters: list[tuple[str, str, str]] = []
        for prop_filter in root.iterfind(".//c:comp-filter[@name='VEVENT']/c:prop-filter", NSMAP):
            match = prop_filter.find("c:text-match", NSMAP)
            text = (match.text or "") if match is not None else ""
            collation = match.get("collation", "i;ascii-casemap") if match is not None else ""
            filters.append((prop_filter.get("name", "").lower(), text, collation))
        if fake.reject_uid_reports and any(name == "uid" for name, _text, _collation in filters):
            return web.Response(status=412, text="Precondition Failed")
        responses = []
        for filename, data in fake.calendars[slug].resources.items():
            calendar = ICalendar.from_ical(data)
            if not _matches(calendar, filters):
                continue
            if not _in_range(calendar, start, end):
                continue
            calendar_data = _el("calendar-data", CALDAV, data.decode())
            responses.append(_response(f"{HOME}{slug}/{filename}", [_el("getetag", text='"1"'), calendar_data]))
        return _multistatus(responses)

    def locate(request: web.Request) -> tuple[Collection, str] | None:
        slug, _, filename = request.path.removeprefix(HOME).partition("/")
        collection = fake.calendars.get(slug)
        if collection is None or not filename:
            return None
        return collection, filename

    async def get(request: web.Request) -> web.Response:
        found = locate(request)
        if found is None or found[1] not in found[0].resources:
            return web.Response(status=404)
        collection, filename = found
        return web.Response(body=collection.resources[filename], content_type="text/calendar", headers={"ETag": '"1"'})

    async def put(request: web.Request) -> web.Response:
        found = locate(request)
        if found is None:
            return web.Response(status=404)
        collection, filename = found
        created = filename not in collection.resources
        collection.resources[filename] = await request.read()
        return web.Response(status=201 if created else 204, headers={"ETag": '"1"'})

    async def delete(request: web.Request) -> web.Response:
        found = locate(request)
        if found is None or found[1] not in found[0].resources:
            return web.Response(status=404)
        collection, filename = found
        del collection.resources[filename]
        return web.Response(status=204)

    async def options(_request: web.Request) -> web.Response:
        return web.Response(headers={"DAV": "1, 2, 3, calendar-access", "Allow": "OPTIONS, GET, PUT, DELETE, PROPFIND, REPORT"})

    app = web.Application(middlewares=[record])
    app.router.add_route("PROPFIND", "/{tail:.*}", propfind)
    app.router.add_route("REPORT", "/{tail:.*}", report)
    app.router.add_route("OPTIONS", "/{tail:.*}", options)
    app.router.add_get("/{tail:.*}", get)
    app.router.add_put("/{tail:.*}", put)
    app.router.add_delete("/{tail:.*}", delete)
    return app


@asynccontextmanager
async def fake_caldav() -> AsyncIterator[FakeCalDav]:
    """Serve a fresh ``FakeCalDav``; its ``base_url`` is set once listening."""
    fake = FakeCalDav()
    server = TestServer(_app(fake), host="127.0.0.1")
    await server.start_server()
    fake.base_url = str(server.make_url("")).rstrip("/")
    try:
        yield fake
    finally:
        await server.close()
