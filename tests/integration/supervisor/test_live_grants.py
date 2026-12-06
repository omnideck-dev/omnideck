"""Real subprocess grant control, persistence, and lifecycle serialization."""

import asyncio

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from integrations import SupervisorError
from tests.integration.supervisor.support import CREDS, GET, SET, add_test, ask, broker_pid, broker_pids, call, connection, fixture_catalog, http_catalog, paused, read_only, running


@pytest.fixture
async def added(tmp_path):
    async with running(tmp_path, fixture_catalog()) as sup:
        record = await add_test(sup)
        yield sup, record["id"], record["socket"]


async def test_live_revocation_keeps_process_state_and_survives_restart(tmp_path, added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    await call(socket, SET, {"value": "retained"})
    await ask(sup, "update", id=connection_id, operation_grants=[GET])
    assert broker_pid(socket) == pid
    assert (await call(socket, GET))["result"]["value"] == "retained"
    assert (await call(socket, SET, {"value": "denied"}))["error"]["code"] == "PERMISSION_DENIED"
    await sup.stop()
    await sup.start()
    restored = await connection(sup, connection_id)
    assert restored["operation_grants"] == [GET]
    assert broker_pid(restored["socket"]) != pid
    assert (await call(restored["socket"], SET, {"value": "denied"}))["error"]["code"] == "PERMISSION_DENIED"


async def test_tool_socket_cannot_change_grants(added):
    sup, connection_id, socket = added
    await ask(sup, "update", id=connection_id, operation_grants=[GET])
    for verb in ("update_grants", "set_grants", "grants"):
        assert (await call(socket, verb, {"grants": [GET, SET]}))["error"]["code"] == "BAD_REQUEST"
    assert (await call(socket, SET, {"value": "no", "grants": [SET]}))["error"]["code"] == "PERMISSION_DENIED"


async def test_http_inflight_request_finishes_but_later_calls_are_revoked(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def slow(request):
        entered.set()
        await release.wait()
        return web.json_response({"finished": True})

    app = web.Application()
    app.router.add_get("/slow", slow)
    async with TestServer(app) as upstream, running(tmp_path, http_catalog()) as sup:
        request_task = None
        try:
            added = await ask(sup, "add", slug="http", label="local", operation_grants=["http.request"], auth_blob={
                "base_url": str(upstream.make_url("/")), "header_name": "Authorization",
                "header_template": "Bearer {token}", "token": "local",
            })
            socket = added["socket"]
            pid = broker_pid(socket)
            request_task = asyncio.create_task(call(socket, "http.request", {"method": "GET", "path": "/slow"}))
            await asyncio.wait_for(entered.wait(), 2)
            await asyncio.wait_for(ask(sup, "update", id=added["id"], operation_grants=[]), 2)
            assert broker_pid(socket) == pid
            assert not request_task.done()
            denied = await call(socket, "http.request", {"method": "GET", "path": "/slow"})
            assert denied["error"]["code"] == "PERMISSION_DENIED"
            release.set()
            assert (await asyncio.wait_for(request_task, 2))["result"]["status"] == 200
        finally:
            release.set()
            if request_task is not None:
                await asyncio.gather(request_task, return_exceptions=True)


async def test_unacknowledged_update_stops_broker_and_keeps_revocation(added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    with paused(pid), pytest.raises(SupervisorError, match="reconnect required"):
        await ask(sup, "update", id=connection_id, operation_grants=[GET])
    assert pid not in broker_pids(sup.sockets_dir)
    record = await connection(sup, connection_id)
    assert record["state"] == "broken"
    assert record["socket"] is None
    assert record["operation_grants"] == [GET]
    await sup.stop()
    await sup.start()
    restored = await connection(sup, connection_id)
    assert (await call(restored["socket"], SET, {"value": "no"}))["error"]["code"] == "PERMISSION_DENIED"


async def test_persistence_failure_stops_broker_before_applying_grants(added):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    with read_only(sup.vault_dir / "creds"), pytest.raises(SupervisorError, match="persist"):
        await ask(sup, "update", id=connection_id, operation_grants=[GET])
    assert pid not in broker_pids(sup.sockets_dir)
    record = await connection(sup, connection_id)
    assert record["state"] == "broken"
    assert record["socket"] is None


@pytest.mark.parametrize("next_action", ["update", "reconnect", "remove"])
async def test_grant_handoff_serializes_with_other_mutations(added, next_action):
    sup, connection_id, socket = added
    pid = broker_pid(socket)
    with paused(pid):
        first = asyncio.create_task(ask(sup, "update", id=connection_id, operation_grants=[GET]))
        await asyncio.sleep(0.2)
        if next_action == "update":
            work = ask(sup, "update", id=connection_id, operation_grants=[])
        elif next_action == "reconnect":
            work = ask(sup, "reconnect", id=connection_id, auth_blob=dict(CREDS))
        else:
            work = ask(sup, "remove", id=connection_id)
        second = asyncio.create_task(work)
        await asyncio.sleep(0.2)
        assert not first.done()
        assert not second.done()
    await asyncio.wait_for(asyncio.gather(first, second), 5)
    record = await connection(sup, connection_id)
    if next_action == "remove":
        assert record is None
    else:
        assert record["operation_grants"] == ([] if next_action == "update" else [GET])
        assert broker_pid(record["socket"]) == pid
        assert (await call(record["socket"], SET, {"value": "no"}))["error"]["code"] == "PERMISSION_DENIED"
