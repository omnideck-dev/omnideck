"""Brokerless reconnect starts once, saves after READY, and cleans up failures."""

import pytest

from integrations import SupervisorError
from tests.integration.supervisor.support import CREDS, GET, SET, add_test, ask, broker_pids, call, connection, fixture_catalog, read_only, running, vault_snapshot

REPLACEMENT = {**CREDS, "marker": "replacement"}


@pytest.fixture
async def degraded(tmp_path):
    async with running(tmp_path, fixture_catalog()) as sup:
        connection_id = (await add_test(sup))["id"]
        await ask(sup, "update", id=connection_id, operation_grants=[GET])
        with read_only(sup.vault_dir / "creds"), pytest.raises(SupervisorError):
            await ask(sup, "update", id=connection_id, operation_grants=[])
        record = await connection(sup, connection_id)
        assert record["state"] == "broken"
        assert record["socket"] is None
        yield sup, connection_id


async def test_reconnect_starts_one_broker_and_survives_restart(degraded):
    sup, connection_id = degraded
    reconnected = await ask(sup, "reconnect", id=connection_id, auth_blob=REPLACEMENT)
    assert reconnected["state"] == "running"
    assert reconnected["operation_grants"] == [GET]
    assert len(broker_pids(sup.sockets_dir)) == 1
    assert (await call(reconnected["socket"], SET, {"value": "denied"}))["error"]["code"] == "PERMISSION_DENIED"
    await sup.stop()
    await sup.start()
    restored = await connection(sup, connection_id)
    assert restored["state"] == "running"
    assert restored["operation_grants"] == [GET]


async def test_rejected_startup_does_not_save_or_retry_old_credentials(degraded):
    sup, connection_id = degraded
    before = vault_snapshot(sup)
    with pytest.raises(SupervisorError) as failure:
        await ask(sup, "reconnect", id=connection_id, auth_blob={"token": "wrong-secret"})
    assert failure.value.code == "AUTH"
    record = await connection(sup, connection_id)
    assert record["state"] == "auth_failed"
    assert record["socket"] is None
    assert broker_pids(sup.sockets_dir) == set()
    assert vault_snapshot(sup) == before
    assert (await ask(sup, "reconnect", id=connection_id, auth_blob=REPLACEMENT))["state"] == "running"


async def test_save_failure_stops_candidate_without_fallback(degraded):
    sup, connection_id = degraded
    before = vault_snapshot(sup)
    with read_only(sup.vault_dir / "creds"), pytest.raises(SupervisorError, match="could not save") as failure:
        await ask(sup, "reconnect", id=connection_id, auth_blob=REPLACEMENT)
    assert failure.value.code == "INTERNAL"
    assert broker_pids(sup.sockets_dir) == set()
    record = await connection(sup, connection_id)
    assert record["state"] == "broken"
    assert record["socket"] is None
    assert vault_snapshot(sup) == before


async def test_degraded_reconnect_can_replace_unreadable_old_credentials(degraded):
    sup, connection_id = degraded
    [enc] = sup.vault_dir.rglob(f"{connection_id}.enc")
    enc.write_bytes(b"corrupt ciphertext")
    assert (await ask(sup, "reconnect", id=connection_id, auth_blob=REPLACEMENT))["state"] == "running"
    await sup.stop()
    await sup.start()
    assert (await connection(sup, connection_id))["state"] == "running"
