"""The email broker process against local IMAP and SMTP fakes."""

from __future__ import annotations

import base64
import email
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from tests.catalog_entries import OPERATIONS_BY_GROUP
from tests.integration.broker_runtime.broker_process import BrokerProcess, running_broker, start_broker
from tests.integration.integrations.fixtures.fake_email import FakeEmail, certificate_file

MODULE = "brokers._email_broker"


@asynccontextmanager
async def fake_email() -> AsyncIterator[FakeEmail]:
    fake = FakeEmail()
    await fake.start()
    try:
        yield fake
    finally:
        await fake.stop()


def broker_env(fake: FakeEmail, tmp_path: Path, **overrides: str) -> dict[str, str]:
    return {
        "IMAP_HOST": fake.imap_host, "IMAP_PORT": str(fake.imap_port),
        "SMTP_HOST": fake.smtp_host, "SMTP_PORT": str(fake.smtp_port),
        "SSL_CERT_FILE": str(certificate_file()),
        "EMAIL_USER": fake.user, "EMAIL_PASS": fake.password,
        "ATTACHMENTS_DIR": str(tmp_path / "attachments"), **overrides,
    }


@asynccontextmanager
async def email_broker(fake: FakeEmail, tmp_path: Path, **overrides: str) -> AsyncIterator[BrokerProcess]:
    async with running_broker(
        MODULE, tmp_path, grants=OPERATIONS_BY_GROUP["email"], env=broker_env(fake, tmp_path, **overrides),
    ) as broker:
        yield broker


def seed(fake: FakeEmail, raw: bytes, mailbox: str = "INBOX") -> str:
    headers = b"From: alice@example.com\r\nTo: larry@test.local\r\nSubject: body test\r\n"
    return str(fake.mailboxes[mailbox].append(headers + raw).uid)


async def body_of(broker: BrokerProcess, uid: str) -> str:
    response = await broker.call("email.messages.get", {"folder": "INBOX", "uid": uid})
    return response["result"]["message"]["body_text"]


async def test_lists_searches_and_moves_messages(tmp_path: Path) -> None:
    async with fake_email() as fake:
        first = fake.add_message("INBOX", from_="alice@example.com", to=fake.user, subject="lunch", body="tacos")
        second = fake.add_message("INBOX", from_="bob@example.com", to=fake.user, subject="report", body="numbers")
        async with email_broker(fake, tmp_path) as broker:
            mailboxes = (await broker.call("email.mailboxes.list"))["result"]["mailboxes"]
            listed = (await broker.call("email.messages.list", {"folder": "INBOX"}))["result"]["headers"]
            found = (await broker.call("email.messages.search", {"folder": "INBOX", "query": "tacos"}))["result"]
            missing = (await broker.call("email.messages.search", {"folder": "INBOX", "query": "absent"}))["result"]
            moved = await broker.call("email.messages.move", {
                "folder": "INBOX", "uids": [str(first), str(second), "999"], "dest_folder": "Archive 2026",
            })
            empty = (await broker.call("email.messages.list", {"folder": "INBOX"}))["result"]["headers"]
    assert sorted(m["name"] for m in mailboxes) == ["INBOX", "Sent", "Trash"]
    assert {h["subject"] for h in listed} == {"lunch", "report"}
    assert [h["subject"] for h in found["headers"]] == ["lunch"]
    assert missing["headers"] == []
    assert moved["result"] == {"moved": True}
    assert empty == []
    assert len(fake.mailboxes["Archive 2026"].messages) == 2


@pytest.mark.parametrize("args,message", [
    ({"folder": "INBOX", "uids": [], "dest_folder": "Trash"}, "'uids' required"),
    ({"folder": "INBOX", "uids": [str(n) for n in range(201)], "dest_folder": "Trash"}, "more than 200"),
])
async def test_move_rejects_empty_and_oversize_batches(tmp_path: Path, args: dict, message: str) -> None:
    async with fake_email() as fake, email_broker(fake, tmp_path) as broker:
        response = await broker.call("email.messages.move", args)
    assert response["error"]["code"] == "BAD_REQUEST"
    assert message in response["error"]["message"]


async def test_attachments_are_listed_and_downloaded_without_name_collisions(tmp_path: Path) -> None:
    payload = b"\x89PNG fake png bytes"
    async with fake_email() as fake:
        uid = fake.add_message(
            "INBOX", from_="alice@example.com", to=fake.user, subject="photo", body="see attached",
            attachments=[("photo.png", "image/png", payload)],
        )
        async with email_broker(fake, tmp_path) as broker:
            message = (await broker.call("email.messages.get", {"folder": "INBOX", "uid": str(uid)}))["result"]["message"]
            args = {"folder": "INBOX", "uid": str(uid), "attachment_id": "2"}
            first = (await broker.call("email.attachments.download", args))["result"]
            second = (await broker.call("email.attachments.download", args))["result"]
            unknown = await broker.call("email.attachments.download", {**args, "attachment_id": "99"})
    assert "see attached" in message["body_text"]
    assert [(a["id"], a["filename"], a["mime_type"], a["size"]) for a in message["attachments"]] == [
        ("2", "photo.png", "image/png", len(payload)),
    ]
    assert Path(first["path"]).read_bytes() == payload
    assert Path(first["path"]).name == "photo.png"
    assert first["path"] != second["path"]
    assert Path(second["path"]).read_bytes() == payload
    assert unknown["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("raw,expected,absent", [
    (
        b'Content-Type: multipart/alternative; boundary="alt"\r\n\r\n'
        b"--alt\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nPlain receipt\r\n"
        b"--alt\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
        b"<p><strong>Rich receipt</strong></p>\r\n--alt--\r\n",
        "**Rich receipt**", "Plain receipt",
    ),
    (
        b'Content-Type: multipart/alternative; boundary="alt"\r\n\r\n'
        b"--alt\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nplain fallback\r\n"
        b"--alt\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<html><body></body></html>\r\n--alt--\r\n",
        "plain fallback", None,
    ),
    (
        b'Content-Type: multipart/mixed; boundary="mixed"\r\n\r\n'
        b"--mixed\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nFirst section\r\n"
        b"--mixed\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>Second section</p>\r\n"
        b"--mixed\r\nContent-Type: text/html; charset=utf-8\r\n"
        b'Content-Disposition: attachment; filename="document.html"\r\n\r\n'
        b"<p>Attached document</p>\r\n--mixed--\r\n",
        "First section\n\nSecond section", "Attached document",
    ),
    (
        b'Content-Type: multipart/related; boundary="related"; start="<body>"\r\n\r\n'
        b"--related\r\nContent-Type: image/png\r\nContent-ID: <logo>\r\n\r\nPNG\r\n"
        b"--related\r\nContent-Type: text/html; charset=utf-8\r\nContent-ID: <body>\r\n\r\n"
        b"<p>Related body</p>\r\n--related--\r\n",
        "Related body", None,
    ),
    (
        b'Content-Type: multipart/related; boundary="related"\r\n\r\n'
        b"--related\r\nContent-Type: image/png\r\nContent-ID: <logo>\r\n"
        b'Content-Disposition: inline; filename="logo.png"\r\n\r\nPNG\r\n'
        b"--related\r\nContent-Type: text/html; charset=utf-8\r\nContent-ID: <body>\r\n\r\n"
        b"<p>Fallback body</p>\r\n--related--\r\n",
        "Fallback body", None,
    ),
    (
        b"Content-Type: text/plain; charset=iso-8859-1\r\n\r\n" + "café receipt".encode("iso-8859-1"),
        "café receipt", None,
    ),
    (
        b"Content-Type: text/plain; charset=x-unknown\r\n\r\n" + "naïve".encode(),
        "naïve", None,
    ),
    (
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b'<style>p{color:red}</style><script>alert(1)</script>'
        b'<p>Hello <b>world</b> &amp; see <a href="https://example.com">site</a>.</p><ul><li>one</li></ul>',
        "**world** & see [site](<https://example.com>)", "alert",
    ),
])
async def test_message_bodies_render_the_best_readable_part(
    tmp_path: Path, raw: bytes, expected: str, absent: str | None,
) -> None:
    async with fake_email() as fake:
        uid = seed(fake, raw)
        async with email_broker(fake, tmp_path) as broker:
            body = await body_of(broker, uid)
    assert expected in body
    if absent:
        assert absent not in body
    assert "<" not in body.replace("<https://example.com>", "")


async def test_encoded_headers_are_decoded_in_listings(tmp_path: Path) -> None:
    subject = "=?utf-8?b?" + base64.b64encode("Café ☕".encode()).decode() + "?="
    raw = (
        f"From: alice@example.com\r\nTo: larry@test.local\r\nSubject: {subject}\r\n"
        "Date: Tue, 01 Jul 2025 09:30:00 +0000\r\n\r\nbody"
    ).encode()
    async with fake_email() as fake:
        fake.mailboxes["INBOX"].append(raw)
        async with email_broker(fake, tmp_path) as broker:
            header, = (await broker.call("email.messages.list", {"folder": "INBOX"}))["result"]["headers"]
    assert header["subject"] == "Café ☕"
    assert header["date"].startswith("2025-07-01T09:30:00")


async def test_send_with_attachments_produces_multipart(tmp_path: Path) -> None:
    payload = b"\x89PNG fake-png-bytes"
    async with fake_email() as fake, email_broker(fake, tmp_path) as broker:
        response = await broker.call("email.messages.send", {
            "to": ["alice@example.com", "bob@example.com"], "subject": "see attached", "body": "hello",
            "attachments": [{"filename": "logo.png", "mime_type": "image/png", "data_b64": base64.b64encode(payload).decode()}],
        })
    assert response["result"]["sent"] is True
    sent, = fake.outbox
    assert sent.rcpt_to == ["alice@example.com", "bob@example.com"]
    body, attachment = email.message_from_bytes(sent.raw).get_payload()
    assert "hello" in body.get_payload()
    assert attachment.get_filename() == "logo.png"
    assert attachment.get_payload(decode=True) == payload


@pytest.mark.parametrize("args,message", [
    ({"subject": "s", "body": "b"}, "'to'"),
    ({"to": ["a@example.com"], "subject": "s", "body": "b",
      "attachments": [{"filename": "a", "mime_type": "text/plain", "data_b64": "not base64!"}]}, "base64"),
    ({"to": ["a@example.com"], "subject": "s", "body": "b", "attachments": [{"filename": "a"}]}, "attachments"),
])
async def test_invalid_sends_are_rejected_before_smtp(tmp_path: Path, args: dict, message: str) -> None:
    async with fake_email() as fake, email_broker(fake, tmp_path) as broker:
        response = await broker.call("email.messages.send", args)
    assert response["error"]["code"] == "BAD_REQUEST"
    assert message in response["error"]["message"]
    assert fake.outbox == []


async def test_operations_recover_from_an_idle_drop(tmp_path: Path) -> None:
    async with fake_email() as fake:
        uid = fake.add_message("INBOX", from_="alice@example.com", to=fake.user, subject="hi", body="still here")
        async with email_broker(fake, tmp_path) as broker:
            for operation, args in [
                ("email.mailboxes.list", {}),
                ("email.messages.list", {"folder": "INBOX"}),
                ("email.messages.search", {"folder": "INBOX", "query": "still"}),
                ("email.messages.get", {"folder": "INBOX", "uid": str(uid)}),
            ]:
                fake.force_drop_next_imap = True
                assert "result" in await broker.call(operation, args), operation


async def test_send_is_not_available_without_smtp_configuration(tmp_path: Path) -> None:
    async with fake_email() as fake:
        env = broker_env(fake, tmp_path)
        del env["SMTP_HOST"], env["SMTP_PORT"]
        async with running_broker(MODULE, tmp_path, grants=["email.messages.send"], env=env) as broker:
            response = await broker.call("email.messages.send", {"to": ["a@example.com"], "subject": "s", "body": "b"})
    assert response["error"]["code"] == "BAD_REQUEST"
    assert "not implemented" in response["error"]["message"]


@pytest.mark.parametrize("rejection", ["reject_next_n_imap_logins", "reject_next_n_smtp_auths"])
async def test_rejected_startup_login_exits_with_auth_code(tmp_path: Path, rejection: str) -> None:
    async with fake_email() as fake:
        setattr(fake, rejection, 1)
        with pytest.raises(RuntimeError, match="code 77"):
            await start_broker(MODULE, tmp_path, grants=OPERATIONS_BY_GROUP["email"], env=broker_env(fake, tmp_path))


@pytest.mark.parametrize("host_field,logins", [("IMAP_HOST", []), ("SMTP_HOST", ["imap"])])
async def test_password_is_not_sent_when_the_certificate_names_another_host(
    tmp_path: Path, host_field: str, logins: list[str],
) -> None:
    async with fake_email() as fake:
        with pytest.raises(RuntimeError, match="code 1$"):
            async with email_broker(fake, tmp_path, **{host_field: "localhost"}):
                pass
    assert fake.logins == logins
