"""Brokers receive only the environment the supervisor chooses to pass."""

from pathlib import Path

from tests.integration.supervisor.support import add_test, broker_pid, fixture_catalog, running


async def test_broker_does_not_inherit_supervisor_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "supervisor-only-secret")
    async with running(tmp_path, fixture_catalog()) as sup:
        record = await add_test(sup)
        env = Path(f"/proc/{broker_pid(record['socket'])}/environ").read_bytes()
    names = {entry.split(b"=", 1)[0] for entry in env.split(b"\0") if entry}
    assert b"supervisor-only-secret" not in env
    assert b"PATH" in names
    assert b"BROKER_SOCKET" in names
