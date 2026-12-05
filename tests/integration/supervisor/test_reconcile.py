"""Startup reconciliation rehydrates the vault written by an earlier supervisor."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tests.catalog_entries import OPERATIONS_BY_GROUP
from supervisor import migrate
from tests.integration.supervisor.support import GET, add_test, ask, call, connection, fixture_catalog, running
from tests.integration.integrations.fixtures._catalog import make_fake_email_catalog
from tests.integration.integrations.fixtures.fake_email import FakeEmail
from tests.local_supervisor import LocalSupervisor

pytestmark = pytest.mark.usefixtures("trust_fake_email")

ALL = sorted(OPERATIONS_BY_GROUP["email"] | OPERATIONS_BY_GROUP["calendar"])


@pytest.fixture
async def fake():
    server = FakeEmail()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


async def add_icloud(sup, fake, grants=ALL, **auth):
    return await ask(
        sup, "add", slug="icloud", user_suffix="personal", label="iCloud test",
        auth_blob={"email": fake.user, "password": fake.password, **auth}, operation_grants=grants,
    )


def meta_file(tmp_path, connection_id):
    [path] = (tmp_path / "vault").rglob(f"{connection_id}.meta")
    return path


@pytest.mark.parametrize("version", [2, 3])
async def test_startup_preserves_grants_despite_narrower_scope_availability(tmp_path, fake, version):
    base = make_fake_email_catalog(fake)["icloud"]
    readable = frozenset({"email.mailboxes.list"})
    scoped = {"icloud": replace(base, operations=frozenset(), operation_groups=(), scope_operations={
        "full": OPERATIONS_BY_GROUP["email"], "limited": readable,
    })}
    selected = OPERATIONS_BY_GROUP["email"] if version == 2 else frozenset({"email.mailboxes.list", "email.messages.send"})
    async with running(tmp_path, {"icloud": base}) as sup:
        await add_icloud(sup, fake, sorted(selected), scopes="limited")
    if version == 2:
        path = meta_file(tmp_path, "icloud_personal")
        raw = json.loads(path.read_text())
        for field in ("agent_operation_grants", "discovered_operations", "kind"):
            raw.pop(field, None)
        raw.update(version=2, permissions={"email": "rw"})
        path.write_text(json.dumps(raw))
        migrate(tmp_path / "vault")
    for _ in range(2):
        async with running(tmp_path, scoped) as sup:
            [record] = (await ask(sup, "list"))["connections"]
            assert record["operation_grants"] == sorted(selected)
            assert record["available_operation_ids"] == sorted(readable)
            assert {op["id"] for op in record["operations"]} == readable
            sent = await call(record["socket"], "email.messages.send", {
                "to": ["recipient@example.com"], "subject": "Test", "body": "Local only",
            })
            assert "result" in sent, sent
            denied = await call(record["socket"], "calendar.calendars.list")
            assert denied["error"]["code"] == "PERMISSION_DENIED"


async def test_migrated_v2_grants_are_enforced_by_the_respawned_broker(tmp_path, fake):
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        await add_icloud(sup, fake)
    path = meta_file(tmp_path, "icloud_personal")
    raw = json.loads(path.read_text())
    original = {
        "version": 2, "id": raw["id"], "slug": "icloud", "label": raw["label"],
        "permissions": {"email": "r", "calendar": "off"},
        "added_at": raw["added_at"], "updated_at": raw["updated_at"],
    }
    path.write_text(json.dumps(original))
    migrate(tmp_path / "vault")
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        record = await connection(sup, "icloud_personal")
        assert record["operation_grants"] == [
            "email.attachments.download", "email.mailboxes.list", "email.messages.get",
            "email.messages.list", "email.messages.search",
        ]
        assert "result" in await call(record["socket"], "email.mailboxes.list")
        denied = await call(record["socket"], "email.messages.send", {"to": ["a@example.com"], "subject": "x", "body": "y"})
        assert denied["error"]["code"] == "PERMISSION_DENIED"


async def test_reconcile_respawns_persisted_integration(tmp_path, fake):
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        await add_icloud(sup, fake)
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        [record] = (await ask(sup, "list"))["connections"]
        assert record["id"] == "icloud_personal"
        mailboxes = await call(record["socket"], "email.mailboxes.list")
        assert sorted(m["name"] for m in mailboxes["result"]["mailboxes"]) == ["INBOX", "Sent", "Trash"]


async def test_reconcile_skips_slug_missing_from_catalog_without_deleting_it(tmp_path, fake):
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        await add_icloud(sup, fake)
    async with running(tmp_path, {}) as sup:
        assert (await ask(sup, "list"))["connections"] == []
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        assert (await connection(sup, "icloud_personal"))["state"] == "running"


async def test_reconcile_retains_auth_failed_integration_for_reconnect(tmp_path, fake):
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        await add_icloud(sup, fake)
    fake.reject_next_n_imap_logins = 99
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        record = await connection(sup, "icloud_personal")
        assert record["state"] == "auth_failed"
        assert record["socket"] is None
        fake.reject_next_n_imap_logins = 0
        reconnected = await ask(
            sup, "reconnect", id="icloud_personal", kind="integration",
            auth_blob={"email": fake.user, "password": fake.password},
        )
        assert reconnected["state"] == "running"
        assert reconnected["socket"]
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        assert (await connection(sup, "icloud_personal"))["state"] == "running"


async def test_orphan_metadata_without_credentials_is_not_loaded(tmp_path):
    async with running(tmp_path, fixture_catalog()) as sup:
        added = await add_test(sup, [GET])
    [enc] = (tmp_path / "vault").rglob(f"{added['id']}.enc")
    enc.unlink()
    async with running(tmp_path, fixture_catalog()) as sup:
        assert (await ask(sup, "list"))["connections"] == []


async def test_swapped_credential_files_are_rejected(tmp_path):
    async with running(tmp_path, fixture_catalog()) as sup:
        first = (await add_test(sup, [GET], user_suffix="a"))["id"]
        second = (await add_test(sup, [GET], user_suffix="b"))["id"]
    [first_enc] = (tmp_path / "vault").rglob(f"{first}.enc")
    [second_enc] = (tmp_path / "vault").rglob(f"{second}.enc")
    first_bytes, second_bytes = first_enc.read_bytes(), second_enc.read_bytes()
    first_enc.write_bytes(second_bytes)
    second_enc.write_bytes(first_bytes)
    async with running(tmp_path, fixture_catalog()) as sup:
        assert (await ask(sup, "list"))["connections"] == []


async def test_master_key_is_owner_only_and_reused(tmp_path):
    async with running(tmp_path, fixture_catalog()) as sup:
        added = await add_test(sup, [GET])
    key = tmp_path / "vault" / ".master-key"
    assert key.stat().st_mode & 0o777 == 0o600
    original = key.read_bytes()
    async with running(tmp_path, fixture_catalog()) as sup:
        assert (await connection(sup, added["id"]))["state"] == "running"
    assert key.read_bytes() == original


async def test_corrupt_master_key_stops_startup(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / ".master-key").write_bytes(b"too short")
    supervisor = LocalSupervisor(tmp_path, {})
    with pytest.raises(ValueError, match="wrong length"):
        await supervisor.start()
    assert not supervisor.app_sock_path.exists()
    await supervisor.stop()
