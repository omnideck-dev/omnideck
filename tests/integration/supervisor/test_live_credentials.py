"""Credential handoffs to a running child: no restart, rejection, durability, failure."""

import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from integrations import SupervisorError
from tests.integration.supervisor.support import CREDS, GET, SET, add_test, ask, broker_pid, broker_pids, call, connection, fixture_catalog, http_catalog, paused, read_only, running, vault_snapshot


@pytest.fixture
async def added(tmp_path):
    async with running(tmp_path, fixture_catalog()) as sup:
        record = await add_test(sup)
        yield sup, record["id"], record["socket"]


async def test_live_credentials_keep_process_state_and_grants(added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    await call(socket, SET, {"value": "retained"})
    await ask(sup, "update", id=connection_id, operation_grants=[GET])
    reconnected = await ask(sup, "reconnect", id=connection_id, auth_blob={**CREDS, "marker": "new"})
    assert reconnected["state"] == "running"
    assert reconnected["operation_grants"] == [GET]
    assert broker_pid(socket) == pid
    assert (await call(socket, GET))["result"]["value"] == "retained"
    assert (await call(socket, SET, {"value": "no"}))["error"]["code"] == "PERMISSION_DENIED"
    await sup.stop()
    await sup.start()
    assert (await connection(sup, connection_id))["state"] == "running"


async def test_rejected_credentials_leave_process_and_vault_unchanged(added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    before = vault_snapshot(sup)
    with pytest.raises(SupervisorError) as rejected:
        await ask(sup, "reconnect", id=connection_id, auth_blob={"token": "wrong-secret"})
    assert rejected.value.code == "AUTH"
    assert "wrong-secret" not in str(rejected.value)
    assert broker_pid(socket) == pid
    assert (await connection(sup, connection_id))["state"] == "running"
    assert vault_snapshot(sup) == before
    assert "result" in await call(socket, GET)
    await ask(sup, "reconnect", id=connection_id, auth_blob=dict(CREDS))
    await ask(sup, "update", id=connection_id, operation_grants=[GET])


async def test_failed_storage_recovery_stops_the_broker(added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    with read_only(sup.vault_dir / "creds"), pytest.raises(SupervisorError, match="credential recovery failed"):
        await ask(sup, "reconnect", id=connection_id, auth_blob={**CREDS, "marker": "new"})
    record = await connection(sup, connection_id)
    assert record["state"] == "broken"
    assert record["socket"] is None
    assert pid not in broker_pids(sup.sockets_dir)


async def test_credential_commands_not_callable_on_tool_socket(added):
    _sup, _connection_id, socket = added
    for command in ("prepare_credentials", "activate_credentials", "discard_credentials"):
        result = await call(socket, command, {"credentials": {"TEST_TOKEN": "wrong"}})
        assert result["error"]["code"] == "BAD_REQUEST"
    assert "result" in await call(socket, GET)


async def test_grant_edit_waits_for_credential_update(added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    with paused(pid):
        reconnect = asyncio.create_task(ask(sup, "reconnect", id=connection_id, auth_blob=dict(CREDS)))
        await asyncio.sleep(0.2)
        update = asyncio.create_task(ask(sup, "update", id=connection_id, operation_grants=[GET]))
        await asyncio.sleep(0.2)
        assert not reconnect.done()
        assert not update.done()
    await asyncio.wait_for(asyncio.gather(reconnect, update), 5)
    assert (await connection(sup, connection_id))["operation_grants"] == [GET]
    assert (await call(socket, SET, {"value": "no"}))["error"]["code"] == "PERMISSION_DENIED"


async def test_http_live_update_uses_new_token_persists_it_and_rejects_invalid_config(tmp_path):
    seen = []

    async def upstream_handler(request):
        seen.append(request.headers.get("Authorization"))
        return web.json_response({"ok": True})

    app = web.Application()
    app.router.add_get("/", upstream_handler)
    async with TestServer(app) as upstream:
        auth = {"base_url": str(upstream.make_url("/")), "header_name": "Authorization",
                "header_template": "Bearer {token}", "token": "old"}
        async with running(tmp_path, http_catalog()) as sup:
            added = await ask(sup, "add", slug="http", label="local", auth_blob=auth, operation_grants=["http.request"])
            socket = added["socket"]
            pid = broker_pid(socket)
            await call(socket, "http.request", {"method": "GET", "path": "/"})
            await ask(sup, "reconnect", id=added["id"], auth_blob={**auth, "token": "new"})
            assert broker_pid(socket) == pid
            await call(socket, "http.request", {"method": "GET", "path": "/"})
            with pytest.raises(SupervisorError) as rejected:
                await ask(sup, "reconnect", id=added["id"], auth_blob={**auth, "base_url": "invalid"})
            assert rejected.value.code == "BAD_REQUEST"
            assert broker_pid(socket) == pid
            await call(socket, "http.request", {"method": "GET", "path": "/"})
        async with running(tmp_path, http_catalog()) as sup:
            restored = await connection(sup, added["id"])
            await call(restored["socket"], "http.request", {"method": "GET", "path": "/"})
        assert seen == ["Bearer old", "Bearer new", "Bearer new", "Bearer new"]
