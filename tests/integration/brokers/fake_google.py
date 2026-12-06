"""A local stand-in for the Google Calendar, Drive, Gmail, and People REST endpoints."""

from __future__ import annotations

import base64
import itertools
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer

from tests.catalog_entries import OPERATIONS_BY_GROUP
from tests.integration.broker_runtime.broker_process import BrokerProcess, running_broker

MODULE = "tests.integration.brokers.fake_google_broker"


@dataclass
class Call:
    method: str
    path: str
    query: dict[str, str]
    body: Any


@dataclass
class FakeGoogle:
    """Holds provider state and records every request the broker sends."""

    calendars: list[dict[str, Any]] = field(default_factory=list)
    calendar_name: str = "Work"
    events: list[dict[str, Any]] = field(default_factory=list)
    drive_files: dict[str, dict[str, Any]] = field(default_factory=dict)
    drive_content: dict[str, bytes] = field(default_factory=dict)
    drive_list_pages: list[dict[str, Any]] = field(default_factory=list)
    labels: list[dict[str, Any]] = field(default_factory=list)
    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    message_parts: dict[str, bytes] = field(default_factory=dict)
    contacts: list[dict[str, Any]] = field(default_factory=list)
    failures: dict[tuple[str, str], tuple[int, dict[str, Any]]] = field(default_factory=dict)
    calls: list[Call] = field(default_factory=list)
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    uploads: dict[str, tuple[str, dict[str, Any]]] = field(default_factory=dict)

    def calls_to(self, method: str, path: str) -> list[Call]:
        return [call for call in self.calls if call.method == method and call.path == path]

    def fail(self, method: str, path: str, status: int, body: dict[str, Any] | None = None) -> None:
        self.failures[(method, path)] = (status, body or {"error": {"code": status, "message": "fake failure"}})

    def next_id(self, prefix: str) -> str:
        return f"{prefix}-{next(self._ids)}"


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status)


async def _optional_json(request: web.Request) -> dict[str, Any]:
    raw = await request.read()
    return json.loads(raw) if raw else {}


def _app(fake: FakeGoogle) -> web.Application:
    @web.middleware
    async def record(request: web.Request, handler: Any) -> web.StreamResponse:
        raw = await request.read()
        body: Any = None
        if raw:
            try:
                body = json.loads(raw)
            except ValueError:
                body = raw
        fake.calls.append(Call(request.method, request.path, dict(request.query), body))
        failure = fake.failures.get((request.method, request.path))
        if failure is not None:
            return _json(failure[1], failure[0])
        return await handler(request)

    async def calendar_list(_request: web.Request) -> web.Response:
        return _json({"items": fake.calendars})

    async def events_list(request: web.Request) -> web.Response:
        query = request.query.get("q", "").lower()
        items = [e for e in fake.events if query in e.get("summary", "").lower()]
        return _json({"summary": fake.calendar_name, "items": items})

    async def events_insert(request: web.Request) -> web.Response:
        body = await request.json()
        return _json({"id": fake.next_id("event"), **body})

    async def events_patch(request: web.Request) -> web.Response:
        body = await request.json()
        return _json({"id": request.match_info["event_id"], **body})

    async def events_delete(_request: web.Request) -> web.Response:
        return web.Response(status=204)

    async def files_list(_request: web.Request) -> web.Response:
        if fake.drive_list_pages:
            return _json(fake.drive_list_pages.pop(0))
        return _json({"files": list(fake.drive_files.values())})

    async def files_get(request: web.Request) -> web.Response:
        file_id = request.match_info["file_id"]
        if file_id not in fake.drive_files:
            return _json({"error": {"code": 404}}, 404)
        if request.query.get("alt") == "media":
            return web.Response(body=fake.drive_content[file_id], content_type="application/octet-stream")
        return _json(fake.drive_files[file_id])

    async def files_export(request: web.Request) -> web.Response:
        return web.Response(body=fake.drive_content[request.match_info["file_id"]], content_type="text/plain")

    async def files_create(request: web.Request) -> web.Response:
        body = await request.json()
        resource = {"id": fake.next_id("file"), **body}
        fake.drive_files[resource["id"]] = resource
        return _json(resource)

    async def files_update(request: web.Request) -> web.Response:
        file_id = request.match_info["file_id"]
        body = await _optional_json(request)
        resource = {**fake.drive_files.get(file_id, {"id": file_id}), **body}
        fake.drive_files[file_id] = resource
        return _json(resource)

    async def upload_start(request: web.Request) -> web.Response:
        token = fake.next_id("upload")
        metadata = await _optional_json(request)
        fake.uploads[token] = (request.match_info.get("file_id", ""), metadata)
        location = str(request.url.with_path(f"/upload-session/{token}").with_query({}))
        return web.Response(status=200, headers={"Location": location})

    async def upload_finish(request: web.Request) -> web.Response:
        file_id, metadata = fake.uploads.pop(request.match_info["token"])
        file_id = file_id or fake.next_id("file")
        resource = {**fake.drive_files.get(file_id, {}), "id": file_id, **metadata}
        fake.drive_files[file_id] = resource
        fake.drive_content[file_id] = await request.read()
        return _json(resource)

    async def permissions_create(request: web.Request) -> web.Response:
        return _json({"id": fake.next_id("perm"), **await request.json()})

    async def labels_list(_request: web.Request) -> web.Response:
        return _json({"labels": fake.labels})

    async def messages_list(_request: web.Request) -> web.Response:
        return _json({"messages": [{"id": message_id} for message_id in fake.messages]})

    async def messages_get(request: web.Request) -> web.Response:
        message = fake.messages.get(request.match_info["message_id"])
        if message is None:
            return _json({"error": {"code": 404}}, 404)
        return _json(message)

    async def attachments_get(request: web.Request) -> web.Response:
        data = fake.message_parts[request.match_info["attachment_id"]]
        return _json({"data": base64.urlsafe_b64encode(data).decode().rstrip("=")})

    async def messages_send(_request: web.Request) -> web.Response:
        return _json({"id": fake.next_id("sent")})

    async def messages_modify(request: web.Request) -> web.Response:
        return _json({"id": request.match_info["message_id"]})

    async def connections_list(_request: web.Request) -> web.Response:
        return _json({"connections": fake.contacts})

    async def contacts_search(_request: web.Request) -> web.Response:
        return _json({"results": [{"person": person} for person in fake.contacts]})

    app = web.Application(middlewares=[record])
    calendar = "/calendar/v3"
    app.router.add_get(f"{calendar}/users/me/calendarList", calendar_list)
    app.router.add_get(f"{calendar}/calendars/{{calendar_id}}/events", events_list)
    app.router.add_post(f"{calendar}/calendars/{{calendar_id}}/events", events_insert)
    app.router.add_patch(f"{calendar}/calendars/{{calendar_id}}/events/{{event_id}}", events_patch)
    app.router.add_delete(f"{calendar}/calendars/{{calendar_id}}/events/{{event_id}}", events_delete)
    drive = "/drive/v3"
    app.router.add_get(f"{drive}/files", files_list)
    app.router.add_post(f"{drive}/files", files_create)
    app.router.add_get(f"{drive}/files/{{file_id}}", files_get)
    app.router.add_patch(f"{drive}/files/{{file_id}}", files_update)
    app.router.add_get(f"{drive}/files/{{file_id}}/export", files_export)
    app.router.add_post(f"{drive}/files/{{file_id}}/permissions", permissions_create)
    app.router.add_post(f"/upload{drive}/files", upload_start)
    app.router.add_patch(f"/upload{drive}/files/{{file_id}}", upload_start)
    app.router.add_put("/upload-session/{token}", upload_finish)
    gmail = "/gmail/v1/users/me"
    app.router.add_get(f"{gmail}/labels", labels_list)
    app.router.add_get(f"{gmail}/messages", messages_list)
    app.router.add_get(f"{gmail}/messages/{{message_id}}", messages_get)
    app.router.add_get(f"{gmail}/messages/{{message_id}}/attachments/{{attachment_id}}", attachments_get)
    app.router.add_post(f"{gmail}/messages/send", messages_send)
    app.router.add_post(f"{gmail}/messages/{{message_id}}/modify", messages_modify)
    app.router.add_get("/v1/people/me/connections", connections_list)
    app.router.add_get("/v1/people:searchContacts", contacts_search)
    return app


@asynccontextmanager
async def fake_google() -> AsyncIterator[tuple[FakeGoogle, str]]:
    """Serve a fresh ``FakeGoogle`` and yield it with its root URL."""
    fake = FakeGoogle()
    server = TestServer(_app(fake), host="127.0.0.1")
    await server.start_server()
    try:
        yield fake, str(server.make_url("/"))
    finally:
        await server.close()


SCOPE_PREFIX = "https://www.googleapis.com/auth/"
SCOPES_BY_GROUP = {
    "email": "gmail.modify",
    "calendar": "calendar.events",
    "drive": "drive.file",
    "contacts": "contacts.readonly",
}


@asynccontextmanager
async def google_broker(
    root_url: str, tmp_path: Path, *groups: str,
) -> AsyncIterator[BrokerProcess]:
    """Run the Google Workspace broker with the scopes and grants of ``groups``."""
    scopes = " ".join(SCOPE_PREFIX + SCOPES_BY_GROUP[group] for group in groups)
    grants = set().union(*(OPERATIONS_BY_GROUP[group] for group in groups))
    async with running_broker(MODULE, tmp_path, grants=grants, env={
        "OAUTH_ACCESS_TOKEN": "access-token", "OAUTH_SCOPES": scopes,
        "DOWNLOADS_DIR": str(tmp_path / "downloads"), "FAKE_GOOGLE_ROOT_URL": root_url,
    }) as broker:
        yield broker


@asynccontextmanager
async def google(tmp_path: Path, *groups: str) -> AsyncIterator[tuple[FakeGoogle, BrokerProcess]]:
    async with fake_google() as (fake, root_url), google_broker(root_url, tmp_path, *groups) as broker:
        yield fake, broker
