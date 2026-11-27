"""Supervisor and email broker end to end, observed only through sockets and files.

A real ``Supervisor`` runs in-process with a ``tmp_path`` vault and a catalog
that points the real email broker at ``FakeEmail``. Nothing is mocked at the
socket layer.
"""

from __future__ import annotations

import os
import signal
from pathlib import Path

import pytest

from brokering import BrokerDriver, ModelProviderCatalogEntry, OPERATIONS_BY_GROUP, SupervisorError
from tests.integration.supervisor.support import ask, broker_pid, broker_pids, call, connection, running, state_is, wait_for
from tests.integration.integrations.fixtures._catalog import make_fake_email_catalog
from tests.integration.integrations.fixtures.fake_email import FakeEmail

READ_EMAIL = sorted(OPERATIONS_BY_GROUP["email"] - {"email.messages.send", "email.messages.move"})
ALL = sorted(OPERATIONS_BY_GROUP["email"] | OPERATIONS_BY_GROUP["calendar"])
SEND = {"to": ["a@b.com"], "subject": "x", "body": "y"}


@pytest.fixture
async def fake():
    server = FakeEmail()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


@pytest.fixture
async def supervisor(tmp_path, fake):
    async with running(tmp_path, make_fake_email_catalog(fake)) as sup:
        yield sup


async def add_icloud(sup, fake, grants=READ_EMAIL, password=None, label="iCloud test"):
    return await ask(
        sup, "add", slug="icloud", user_suffix="personal", label=label,
        auth_blob={"email": fake.user, "password": password or fake.password}, operation_grants=grants,
    )


def vault_files(sup, connection_id):
    return [path for path in sup.vault_dir.rglob("*") if path.name.startswith(connection_id)]


async def test_add_then_call_broker_then_resolve_then_remove(supervisor, fake):
    result = await add_icloud(supervisor, fake)
    assert result["id"] == "icloud_personal"
    broker_socket = Path(result["socket"])
    assert broker_socket.exists()
    files = vault_files(supervisor, "icloud_personal")
    assert files
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in files)
    assert not list(supervisor.vault_dir.rglob("*.tmp"))

    mailboxes = await call(broker_socket, "email.mailboxes.list")
    assert sorted(m["name"] for m in mailboxes["result"]["mailboxes"]) == ["INBOX", "Sent", "Trash"]

    resolved = await ask(supervisor, "resolve", id="icloud_personal")
    assert resolved["socket"] == str(broker_socket)
    assert resolved["operation_grants"] == READ_EMAIL

    [listed] = (await ask(supervisor, "list"))["connections"]
    assert listed["id"] == "icloud_personal"
    assert listed["operation_grants"] == READ_EMAIL
    assert "email.messages.send" in listed["available_operation_ids"]
    assert not {"permissions", "max_access", "capabilities"} & listed.keys()

    pid = broker_pid(broker_socket)
    assert await ask(supervisor, "remove", id="icloud_personal") == {"id": "icloud_personal"}
    assert vault_files(supervisor, "icloud_personal") == []
    assert pid not in broker_pids(supervisor.sockets_dir)
    with pytest.raises(SupervisorError) as missing:
        await ask(supervisor, "resolve", id="icloud_personal")
    assert missing.value.code == "NOT_FOUND"


async def test_add_with_bad_credentials_returns_auth_error_and_rolls_back(supervisor, fake):
    fake.reject_next_n_imap_logins = 99
    with pytest.raises(SupervisorError) as rejected:
        await add_icloud(supervisor, fake, ALL, password="wrong")
    assert rejected.value.code == "AUTH"
    assert vault_files(supervisor, "icloud_personal") == []
    assert (await ask(supervisor, "list"))["connections"] == []


async def test_add_with_unknown_slug_returns_bad_request(supervisor):
    with pytest.raises(SupervisorError) as rejected:
        await ask(supervisor, "add", slug="made_up_provider", user_suffix="x", label="x", auth_blob={}, operation_grants=[])
    assert rejected.value.code == "BAD_REQUEST"


@pytest.mark.parametrize("verb,args", [
    ("resolve", {"id": "never_added"}),
    ("update", {"id": "never_added", "operation_grants": ["email.mailboxes.list"]}),
    ("remove", {"id": "never_added"}),
])
async def test_unknown_connection_is_not_found(supervisor, verb, args):
    with pytest.raises(SupervisorError) as missing:
        await ask(supervisor, verb, **args)
    assert missing.value.code == "NOT_FOUND"


async def test_update_changes_grants_without_restarting_broker(supervisor, fake):
    socket = (await add_icloud(supervisor, fake))["socket"]
    pid = broker_pid(socket)
    assert (await call(socket, "email.messages.send", SEND))["error"]["code"] == "PERMISSION_DENIED"
    updated = await ask(supervisor, "update", id="icloud_personal", operation_grants=ALL)
    assert updated["operation_grants"] == ALL
    assert updated["state"] == "running"
    assert updated["socket"] == socket
    assert broker_pid(socket) == pid
    sent = await call(socket, "email.messages.send", SEND)
    assert sent["result"]["sent"] is True
    assert (await connection(supervisor, "icloud_personal"))["operation_grants"] == ALL


async def test_update_changes_label(supervisor, fake):
    await add_icloud(supervisor, fake, ALL, label="Original")
    assert (await ask(supervisor, "update", id="icloud_personal", label="Renamed"))["label"] == "Renamed"
    assert (await connection(supervisor, "icloud_personal"))["label"] == "Renamed"


@pytest.mark.parametrize("args", [{}, {"label": " "}, {"operation_grants": "email.mailboxes.list"}])
async def test_update_rejects_invalid_body(supervisor, fake, args):
    await add_icloud(supervisor, fake, ALL)
    with pytest.raises(SupervisorError) as rejected:
        await ask(supervisor, "update", id="icloud_personal", **args)
    assert rejected.value.code == "BAD_REQUEST"


async def test_update_no_op_when_value_unchanged(supervisor, fake):
    socket = (await add_icloud(supervisor, fake))["socket"]
    pid = broker_pid(socket)
    await ask(supervisor, "update", id="icloud_personal", operation_grants=READ_EMAIL)
    assert broker_pid(socket) == pid


async def test_reconnect_keeps_broker_and_preserves_exact_grants(supervisor, fake):
    socket = (await add_icloud(supervisor, fake, ["email.messages.search"]))["socket"]
    pid = broker_pid(socket)
    fake.password = "replacement-password"
    reconnected = await ask(
        supervisor, "reconnect", id="icloud_personal", auth_blob={"email": fake.user, "password": fake.password},
    )
    assert reconnected["operation_grants"] == ["email.messages.search"]
    assert reconnected["state"] == "running"
    assert broker_pid(socket) == pid
    assert "result" in await call(socket, "email.messages.search", {"folder": "INBOX", "query": "ALL"})


@pytest.mark.parametrize("reject_service", ["imap", "smtp"])
async def test_reconnect_bad_credentials_preserves_previous_connection(supervisor, fake, reject_service):
    socket = (await add_icloud(supervisor, fake, ["email.mailboxes.list"]))["socket"]
    pid = broker_pid(socket)
    if reject_service == "smtp":
        fake.reject_next_n_smtp_auths = 1
    password = "wrong" if reject_service == "imap" else fake.password
    with pytest.raises(SupervisorError) as rejected:
        await ask(supervisor, "reconnect", id="icloud_personal", auth_blob={"email": fake.user, "password": password})
    assert rejected.value.code == "AUTH"
    record = await connection(supervisor, "icloud_personal")
    assert record["state"] == "running"
    assert record["operation_grants"] == ["email.mailboxes.list"]
    assert broker_pid(socket) == pid
    assert "result" in await call(socket, "email.mailboxes.list")


async def test_grant_update_does_not_reauthenticate(supervisor, fake):
    socket = (await add_icloud(supervisor, fake, ["email.mailboxes.list"]))["socket"]
    pid = broker_pid(socket)
    fake.reject_next_n_imap_logins = 1
    grants = ["email.mailboxes.list", "email.messages.send"]
    updated = await ask(supervisor, "update", id="icloud_personal", operation_grants=grants)
    assert updated["state"] == "running"
    assert updated["operation_grants"] == grants
    assert broker_pid(socket) == pid
    assert fake.reject_next_n_imap_logins == 1
    assert "result" in await call(socket, "email.mailboxes.list")


async def test_failed_reconnect_does_not_retry_old_credentials(supervisor, fake):
    socket = (await add_icloud(supervisor, fake, ["email.mailboxes.list"]))["socket"]
    fake.reject_next_n_imap_logins = 99
    os.kill(broker_pid(socket), signal.SIGKILL)
    await wait_for(lambda: state_is(supervisor, "icloud_personal", "auth_failed"))
    with pytest.raises(SupervisorError) as auth:
        await ask(supervisor, "resolve", id="icloud_personal")
    assert auth.value.code == "AUTH"
    fake.reject_next_n_imap_logins = 2
    with pytest.raises(SupervisorError) as rejected:
        await ask(supervisor, "reconnect", id="icloud_personal", auth_blob={"email": fake.user, "password": fake.password})
    assert rejected.value.code == "AUTH"
    assert fake.reject_next_n_imap_logins == 1
    record = await connection(supervisor, "icloud_personal")
    assert record["state"] == "auth_failed"
    assert record["socket"] is None


async def test_list_filters_by_kind_and_model_provider_reconnect_keeps_process(tmp_path, fake):
    entry = ModelProviderCatalogEntry(
        slug="llm_openai", title="OpenAI", provider_protocol="openai",
        driver=BrokerDriver(
            id="test.llm_proxy", command=("python", "-m", "brokers._llm_proxy"),
            env_injection={"api_key": "LLM_API_KEY"},
        ),
        driver_config={"LLM_PROVIDER": "openai", "LLM_BASE_URL": "http://127.0.0.1:1"},
    )
    async with running(tmp_path, {**make_fake_email_catalog(fake), entry.slug: entry}) as sup:
        await add_icloud(sup, fake)
        added = await ask(sup, "add", slug="llm_openai", kind="model_provider", label="OpenAI", auth_blob={"api_key": "old-key"})
        assert added["kind"] == "model_provider"
        assert not {"operation_grants", "permissions"} & added.keys()
        pid = broker_pid(added["socket"])
        for kind in ("integration", "model_provider"):
            listed = await ask(sup, "list", kind=kind)
            assert [item["kind"] for item in listed["connections"]] == [kind]
        assert {item["kind"] for item in (await ask(sup, "list"))["connections"]} == {"integration", "model_provider"}
        reconnected = await ask(sup, "reconnect", id="llm_openai", kind="model_provider", auth_blob={"api_key": "new-key"})
        assert reconnected["kind"] == "model_provider"
        assert reconnected["state"] == "running"
        assert broker_pid(added["socket"]) == pid
