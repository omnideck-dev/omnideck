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


async def test_broker_inherits_custom_certificate_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", "/certs/company.pem")
    monkeypatch.setenv("SSL_CERT_DIR", "/certs")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/certs/bundle.pem")
    async with running(tmp_path, fixture_catalog()) as sup:
        record = await add_test(sup)
        env = Path(f"/proc/{broker_pid(record['socket'])}/environ").read_bytes()
    entries = {entry for entry in env.split(b"\0") if entry}
    assert b"SSL_CERT_FILE=/certs/company.pem" in entries
    assert b"SSL_CERT_DIR=/certs" in entries
    assert b"REQUESTS_CA_BUNDLE=/certs/bundle.pem" in entries
