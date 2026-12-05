"""A crashed broker is respawned; auth failure and removal stop the respawn loop."""

from __future__ import annotations

import asyncio
import os
import signal

import pytest

from tests.catalog_entries import OPERATIONS_BY_GROUP
from integrations import SupervisorError
from tests.integration.supervisor.support import ask, broker_pid, call, connection, running, state_is, wait_for
from tests.integration.integrations.fixtures._catalog import make_fake_email_catalog
from tests.integration.integrations.fixtures.fake_email import FakeEmail

pytestmark = pytest.mark.usefixtures("trust_fake_email")

GRANTS = sorted(OPERATIONS_BY_GROUP["email"] | OPERATIONS_BY_GROUP["calendar"])


@pytest.fixture
async def fake():
    server = FakeEmail()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


@pytest.fixture
async def added(tmp_path, fake):
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        result = await ask(
            sup, "add", slug="icloud", user_suffix="personal", label="iCloud test",
            auth_blob={"email": fake.user, "password": fake.password}, operation_grants=GRANTS,
        )
        yield sup, result["socket"]


async def test_watcher_respawns_broker_after_unexpected_exit(added):
    sup, socket = added
    original = broker_pid(socket)
    os.kill(original, signal.SIGKILL)

    async def respawned():
        record = await connection(sup, "icloud_personal")
        if record["state"] != "running" or record["socket"] is None:
            return False
        try:
            return broker_pid(record["socket"]) != original
        except OSError:
            return False

    await wait_for(respawned)
    record = await connection(sup, "icloud_personal")
    assert "result" in await call(record["socket"], "email.mailboxes.list")


async def test_watcher_marks_auth_failed_when_broker_exits_77(added, fake):
    sup, socket = added
    fake.reject_next_n_imap_logins = 99
    os.kill(broker_pid(socket), signal.SIGKILL)
    await wait_for(lambda: state_is(sup, "icloud_personal", "auth_failed"))
    record = await connection(sup, "icloud_personal")
    assert record["socket"] is None
    with pytest.raises(SupervisorError) as auth:
        await ask(sup, "resolve", id="icloud_personal")
    assert auth.value.code == "AUTH"


async def test_watcher_does_not_respawn_after_remove(added):
    sup, socket = added
    await ask(sup, "remove", id="icloud_personal")
    await asyncio.sleep(2.0)
    assert (await ask(sup, "list"))["connections"] == []
