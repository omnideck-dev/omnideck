"""The Google Workspace broker process: scopes, grants, and provider errors."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.catalog_entries import OPERATIONS_BY_GROUP
from tests.integration.broker_runtime.broker_process import running_broker
from tests.integration.brokers.fake_google import MODULE, SCOPE_PREFIX, SCOPES_BY_GROUP, fake_google, google

PROBES = {
    "email": "email.mailboxes.list",
    "calendar": "calendar.calendars.list",
    "drive": "drive.files.list",
    "contacts": "contacts.people.list",
}


@pytest.mark.parametrize("group", sorted(PROBES))
async def test_a_scope_enables_only_its_own_operations(tmp_path: Path, group: str) -> None:
    all_grants = set().union(*(OPERATIONS_BY_GROUP[name] for name in PROBES))
    async with fake_google() as (_fake, root_url), running_broker(MODULE, tmp_path, grants=all_grants, env={
        "OAUTH_ACCESS_TOKEN": "access-token", "OAUTH_SCOPES": SCOPE_PREFIX + SCOPES_BY_GROUP[group],
        "DOWNLOADS_DIR": str(tmp_path / "downloads"), "FAKE_GOOGLE_ROOT_URL": root_url,
    }) as broker:
        responses = {name: await broker.call(verb) for name, verb in PROBES.items()}
    assert "result" in responses[group]
    for name, response in responses.items():
        if name != group:
            assert response["error"]["code"] == "BAD_REQUEST"
            assert "operation not implemented" in response["error"]["message"]


async def test_rejected_access_token_returns_auth_without_refresh_or_replay(tmp_path: Path) -> None:
    async with google(tmp_path, "email") as (fake, broker):
        fake.fail("POST", "/gmail/v1/users/me/messages/send", 401)
        response = await broker.call("email.messages.send", {"to": ["a@example.test"], "subject": "s", "body": "b"})
    assert response["error"]["code"] == "AUTH"
    assert len(fake.calls_to("POST", "/gmail/v1/users/me/messages/send")) == 1


@pytest.mark.parametrize("status,code,message", [
    (403, "UPSTREAM", "Check provider permissions"),
    (404, "NOT_FOUND", "could not find"),
    (500, "UPSTREAM", "HTTP 500"),
])
async def test_provider_errors_map_to_codes_without_leaking_the_response(
    tmp_path: Path, status: int, code: str, message: str,
) -> None:
    async with google(tmp_path, "drive") as (fake, broker):
        fake.fail("GET", "/drive/v3/files/secret", status, {"error": {"message": "private response"}})
        response = await broker.call("drive.files.get_metadata", {"file_id": "secret"})
    assert response["error"]["code"] == code
    assert message in response["error"]["message"]
    assert "private response" not in response["error"]["message"]
