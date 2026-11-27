"""Envelope and size formatting as rendered by the email tools.

Every email listing line names the integration so the agent cannot copy a
UID from one account into a call against another; Gmail ids and IMAP UIDs
are not interchangeable.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.unit.tools.integrations.tool_caller import BROKER, tool_for

list_email_messages = tool_for("email.messages.list")
download_email_attachment = tool_for("email.attachments.download")


def _patch_call(monkeypatch: pytest.MonkeyPatch, result: Any) -> None:
    async def _fake(integration_id: str, verb: str, args: dict, *, app_sock_path: str) -> Any:
        return result

    monkeypatch.setitem(BROKER, "call", _fake)


async def _lines(monkeypatch: pytest.MonkeyPatch, integration_id: str, header: dict) -> list[str]:
    _patch_call(monkeypatch, {"headers": [header]})
    out = await list_email_messages(integration_id, "INBOX")
    return out.splitlines()[1:]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_envelope_renders_uid_bracket_line(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = await _lines(
        monkeypatch, "email_acme",
        {"uid": "100", "date": "2026-04-25T09:00:00+00:00", "from_": "alice@x", "subject": "hi"},
    )
    assert lines == ["- [100] (email_acme) 2026-04-25T09:00:00+00:00  alice@x  —  hi"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_envelope_substitutes_placeholders_for_missing_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = await _lines(monkeypatch, "email_acme", {})
    assert lines == ["- [?] (email_acme)   (no sender)  —  (no subject)"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_envelope_tags_integration_to_disambiguate_uids(monkeypatch: pytest.MonkeyPatch) -> None:
    gmail = await _lines(monkeypatch, "google_workspace", {"uid": "19eb23e6a2444dd7", "from_": "a@b.com", "subject": "x"})
    icloud = await _lines(monkeypatch, "icloud_larry", {"uid": "16976", "from_": "c@d.com", "subject": "y"})
    assert gmail[0].startswith("- [19eb23e6a2444dd7] (google_workspace) ")
    assert icloud[0].startswith("- [16976] (icloud_larry) ")


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0B"),
        (1023, "1023B"),
        (1024, "1.0KB"),
        (245_120, "239.4KB"),
        (1024 * 1024 - 1, "1024.0KB"),
        (1024 * 1024, "1.0MB"),
        (1_258_291, "1.2MB"),
    ],
)
async def test_size_picks_unit_by_threshold(monkeypatch: pytest.MonkeyPatch, size: int, expected: str) -> None:
    _patch_call(monkeypatch, {"path": "/tmp/a.bin", "filename": "a.bin", "size": size})
    out = await download_email_attachment("email_acme", "INBOX", "1", "att-1")
    assert out == f"Saved 'a.bin' to /tmp/a.bin ({expected})."
