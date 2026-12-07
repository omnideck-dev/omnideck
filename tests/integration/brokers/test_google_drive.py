"""Google Drive verbs through the broker process against a local Drive fake."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from tests.integration.brokers.fake_google import google

FILES = "/drive/v3/files"
DATA = base64.b64encode(b"data").decode()


async def test_every_drive_call_includes_shared_drive_items(tmp_path: Path) -> None:
    async with google(tmp_path, "drive") as (fake, broker):
        fake.drive_files["file-1"] = {"id": "file-1", "name": "report.bin", "mimeType": "application/octet-stream"}
        fake.drive_content["file-1"] = b"bytes"
        responses = [
            await broker.call("drive.files.list", {"folder_id": "folder-1"}),
            await broker.call("drive.files.search", {"query": "name contains 'plan'"}),
            await broker.call("drive.files.get_metadata", {"file_id": "file-1"}),
            await broker.call("drive.files.export", {"file_id": "file-1"}),
            await broker.call("drive.files.upload", {
                "name": "report.txt", "data_b64": DATA, "mime_type": "text/plain", "parent_id": "drive-folder",
            }),
            await broker.call("drive.folders.create", {"name": "Reports", "parent_id": "drive-folder"}),
            await broker.call("drive.files.update", {"file_id": "file-1", "name": "renamed.txt"}),
            await broker.call("drive.files.trash", {"file_id": "file-1"}),
            await broker.call("drive.files.share", {
                "file_id": "file-1", "role": "reader", "type": "user", "email": "guest@example.com",
            }),
        ]
    assert all("result" in response for response in responses), responses
    api_calls = [call for call in fake.calls if call.path.startswith(("/drive/", "/upload/drive/"))]
    assert {(call.method, call.path) for call in api_calls} == {
        ("GET", FILES), ("GET", f"{FILES}/file-1"), ("POST", f"/upload{FILES}"), ("POST", FILES),
        ("PATCH", f"{FILES}/file-1"), ("POST", f"{FILES}/file-1/permissions"),
    }
    assert all(call.query.get("supportsAllDrives") == "true" for call in api_calls)
    for call in fake.calls_to("GET", FILES):
        assert call.query["includeItemsFromAllDrives"] == "true"
        assert call.query["corpora"] == "allDrives"
        assert "incompleteSearch" in call.query["fields"]
    assert fake.calls_to("POST", f"/upload{FILES}")[0].body == {"name": "report.txt", "parents": ["drive-folder"]}
    assert fake.calls_to("POST", FILES)[0].body == {
        "name": "Reports", "mimeType": "application/vnd.google-apps.folder", "parents": ["drive-folder"],
    }
    assert [call.body for call in fake.calls_to("PATCH", f"{FILES}/file-1")] == [
        {"name": "renamed.txt"}, {"trashed": True},
    ]
    assert fake.calls_to("POST", f"{FILES}/file-1/permissions")[0].body == {
        "role": "reader", "type": "user", "emailAddress": "guest@example.com",
    }


@pytest.mark.parametrize("verb,args", [
    ("drive.files.list", {"folder_id": "folder-1"}),
    ("drive.files.search", {"query": "name contains 'plan'"}),
])
async def test_incomplete_search_is_reported_even_without_a_next_page(tmp_path: Path, verb: str, args: dict) -> None:
    async with google(tmp_path, "drive") as (fake, broker):
        fake.drive_list_pages.append({"files": [], "incompleteSearch": True})
        response = await broker.call(verb, args)
    assert response["result"] == {"files": [], "incomplete": True}


async def test_incomplete_search_flagged_on_a_later_page_is_reported(tmp_path: Path) -> None:
    async with google(tmp_path, "drive") as (fake, broker):
        fake.drive_list_pages += [
            {"files": [{"id": "file-1"}], "nextPageToken": "page-2", "incompleteSearch": False},
            {"files": [{"id": "file-2"}], "incompleteSearch": True},
        ]
        response = await broker.call("drive.files.list", {"folder_id": "folder-1", "limit": 10})
    result = response["result"]
    assert [file["id"] for file in result["files"]] == ["file-1", "file-2"]
    assert result["incomplete"] is True
    assert fake.calls_to("GET", FILES)[1].query["pageToken"] == "page-2"


async def test_export_converts_google_docs_and_downloads_other_files(tmp_path: Path) -> None:
    async with google(tmp_path, "drive") as (fake, broker):
        fake.drive_files["doc"] = {"id": "doc", "name": "Plan", "mimeType": "application/vnd.google-apps.document"}
        fake.drive_content["doc"] = b"plan text"
        fake.drive_files["bin"] = {"id": "bin", "name": "photo.png", "mimeType": "image/png"}
        fake.drive_content["bin"] = b"\x89PNG"
        doc = (await broker.call("drive.files.export", {"file_id": "doc"}))["result"]
        binary = (await broker.call("drive.files.export", {"file_id": "bin"}))["result"]
    assert fake.calls_to("GET", f"{FILES}/doc/export")[0].query["mimeType"] == "text/plain"
    assert (doc["filename"], doc["mime_type"], doc["size"]) == ("Plan.txt", "text/plain", 9)
    assert Path(doc["path"]).read_bytes() == b"plan text"
    assert (binary["filename"], binary["mime_type"]) == ("photo.png", "image/png")
    assert Path(binary["path"]).read_bytes() == b"\x89PNG"
