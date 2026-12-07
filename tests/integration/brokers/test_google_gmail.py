"""Gmail and Contacts verbs through the broker process against local API fakes."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pytest

from tests.integration.brokers.fake_google import google

ATTACHMENTS = "/gmail/v1/users/me/messages/m1/attachments/"


def b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


def text_part(text: str) -> dict[str, Any]:
    return {"mimeType": "text/plain", "body": {"data": b64url(text)}}


def file_part(mime_type: str, attachment_id: str, size: int, filename: str = "", disposition: str = "") -> dict[str, Any]:
    part: dict[str, Any] = {"mimeType": mime_type, "body": {"attachmentId": attachment_id, "size": size}}
    if filename:
        part["filename"] = filename
    if disposition:
        part["headers"] = [{"name": "Content-Disposition", "value": disposition}]
    return part


async def get_message(tmp_path: Path, payload: dict[str, Any], parts: dict[str, bytes] | None = None) -> tuple[dict, list[str]]:
    async with google(tmp_path, "email") as (fake, broker):
        fake.messages["m1"] = {"id": "m1", "payload": payload}
        fake.message_parts.update(parts or {})
        response = await broker.call("email.messages.get", {"folder": "INBOX", "uid": "m1"})
    loaded = [call.path.removeprefix(ATTACHMENTS) for call in fake.calls if call.path.startswith(ATTACHMENTS)]
    return response["result"]["message"], loaded


@pytest.mark.parametrize("payload,expected", [
    (text_part("Hello world"), "Hello world"),
    ({"mimeType": "text/plain", "body": {"data": "SGVsbG8"}}, "Hello"),
    ({"mimeType": "multipart/alternative", "body": {"size": 0}, "parts": [
        text_part("Plain version"),
        {"mimeType": "text/html", "body": {"data": b64url("<p>HTML version</p>")}},
    ]}, "HTML version"),
    ({"mimeType": "text/html", "headers": [{"name": "Content-Type", "value": "text/html; charset=utf-8"}],
      "body": {"data": b64url("<p>Hello <strong>world</strong>.</p>")}}, "Hello **world**."),
    ({"mimeType": "multipart/mixed", "parts": [
        text_part("Actual body"),
        {"mimeType": "text/html", "filename": "document.html",
         "headers": [{"name": "Content-Disposition", "value": 'attachment; filename="document.html"'}],
         "body": {"data": b64url("<p>Attached document</p>")}},
    ]}, "Actual body"),
    ({"mimeType": "multipart/mixed", "body": {"size": 0}, "parts": [
        {"mimeType": "multipart/alternative", "body": {"size": 0}, "parts": [text_part("Nested body")]},
        file_part("application/pdf", "att1", 1024, "report.pdf"),
    ]}, "Nested body"),
    ({}, ""),
])
async def test_message_body_renders_the_best_readable_part(tmp_path: Path, payload: dict, expected: str) -> None:
    message, _loaded = await get_message(tmp_path, payload)
    assert message["body_text"] == expected


async def test_invalid_base64_body_renders_empty(tmp_path: Path) -> None:
    message, _loaded = await get_message(tmp_path, {"mimeType": "text/plain", "body": {"data": "not valid ***"}})
    assert message["body_text"] == ""


async def test_large_body_part_is_loaded_by_attachment_id(tmp_path: Path) -> None:
    message, loaded = await get_message(
        tmp_path, {"mimeType": "text/html", "body": {"attachmentId": "body_part", "size": 4096}},
        {"body_part": b"<p>Large <strong>receipt</strong></p>"},
    )
    assert message["body_text"] == "Large **receipt**"
    assert loaded == ["body_part"]


async def test_only_the_selected_alternative_is_loaded(tmp_path: Path) -> None:
    message, loaded = await get_message(tmp_path, {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"attachmentId": "plain_part"}},
        {"mimeType": "text/html", "body": {"attachmentId": "html_part"}},
    ]}, {"plain_part": b"Plain", "html_part": b"<p>Preferred HTML</p>"})
    assert message["body_text"] == "Preferred HTML"
    assert loaded == ["html_part"]


async def test_attachments_list_only_named_non_inline_parts(tmp_path: Path) -> None:
    message, _loaded = await get_message(tmp_path, {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "text/plain", "body": {"data": b64url("body"), "size": 4}},
        file_part("application/pdf", "att_abc", 2048, "report.pdf"),
        file_part("image/png", "att_def", 512, "chart.png"),
        file_part("image/png", "unnamed", 100),
        {"mimeType": "multipart/related", "parts": [
            file_part("image/png", "inline_img", 100, "logo.png", 'inline; filename="logo.png"'),
        ]},
    ]})
    assert message["attachments"] == [
        {"id": "att_abc", "filename": "report.pdf", "mime_type": "application/pdf", "size": 2048},
        {"id": "att_def", "filename": "chart.png", "mime_type": "image/png", "size": 512},
    ]


async def test_message_without_parts_has_no_attachments(tmp_path: Path) -> None:
    message, _loaded = await get_message(tmp_path, text_part("hi"))
    assert message["attachments"] == []


async def test_contacts_are_flattened(tmp_path: Path) -> None:
    async with google(tmp_path, "contacts") as (fake, broker):
        fake.contacts += [
            {"names": [{"displayName": "Alice Smith"}], "emailAddresses": [{"value": "alice@example.com"}],
             "phoneNumbers": [{"value": "+1-555-0100"}], "organizations": [{"name": "Acme Corp", "title": "CEO"}]},
            {"names": [{"displayName": "Bob"}],
             "emailAddresses": [{"value": "bob@work.com"}, {"value": "bob@home.com"}],
             "phoneNumbers": [{"value": "+1-555-0001"}, {"value": "+1-555-0002"}], "organizations": []},
            {},
        ]
        listed = (await broker.call("contacts.people.list"))["result"]["contacts"]
        searched = (await broker.call("contacts.people.search", {"query": "a"}))["result"]["contacts"]
    assert listed == searched == [
        {"name": "Alice Smith", "emails": ["alice@example.com"], "phones": ["+1-555-0100"],
         "organization": "Acme Corp", "title": "CEO"},
        {"name": "Bob", "emails": ["bob@work.com", "bob@home.com"], "phones": ["+1-555-0001", "+1-555-0002"],
         "organization": "", "title": ""},
        {"name": "", "emails": [], "phones": [], "organization": "", "title": ""},
    ]
