"""Vault migration 001 rewrites metadata only, once, with frozen historical grants."""

import json
from datetime import UTC, datetime

import pytest

from tests.catalog_entries import OPERATIONS_BY_GROUP
from supervisor import migrate

EMAIL_READ = {
    "email.mailboxes.list",
    "email.messages.list",
    "email.messages.search",
    "email.messages.get",
    "email.attachments.download",
}


def stage(vault, iid="gmail_example", **overrides):
    now = datetime.now(UTC).isoformat()
    raw = {
        "version": 2, "id": iid, "slug": "gmail", "label": "Example",
        "added_at": now, "updated_at": now, "permissions": {"email": "r"},
    } | overrides
    path = vault / "creds" / f"{iid}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def migrated(vault, iid="gmail_example", **overrides):
    path = stage(vault, iid, **overrides)
    migrate(vault)
    return json.loads(path.read_text())


def backup(vault, iid="gmail_example"):
    return vault / "creds" / f"{iid}.meta.pre-v3.bak"


def test_v2_read_write_expands_once_to_exact_native_operations(tmp_path):
    result = migrated(tmp_path, "icloud_example", slug="icloud", permissions={"email": "r", "calendar": "rw"})
    assert result["version"] == 3
    assert result["kind"] == "integration"
    assert set(result["agent_operation_grants"]) == EMAIL_READ | OPERATIONS_BY_GROUP["calendar"]
    assert "permissions" not in result


def test_v1_write_flag_migrates_without_retaining_global_access(tmp_path):
    raw = {"version": 1, "write_allowed": True}
    path = stage(tmp_path, **raw)
    data = json.loads(path.read_text())
    del data["permissions"]
    path.write_text(json.dumps(data))
    migrate(tmp_path)
    result = json.loads(path.read_text())
    assert set(result["agent_operation_grants"]) == OPERATIONS_BY_GROUP["email"]
    assert "write_allowed" not in result


def test_legacy_http_read_is_denied_without_widening_access(tmp_path):
    result = migrated(tmp_path, "http_example", slug="http", permissions={"http": "r"})
    assert result["agent_operation_grants"] == []


def test_brokered_llm_record_becomes_model_provider_without_fake_grants(tmp_path):
    result = migrated(tmp_path, "llm_openai", slug="llm_openai", permissions={"llm_proxy": "rw"})
    assert result["kind"] == "model_provider"
    assert "permissions" not in result
    assert "agent_operation_grants" not in result


def test_google_mapping_is_frozen_history(tmp_path):
    result = migrated(tmp_path, "google_workspace_example", slug="google_workspace", permissions={"email": "rw"})
    assert "email.messages.send" in result["agent_operation_grants"]
    assert len(result["agent_operation_grants"]) == 7


def test_current_metadata_is_unchanged_even_for_a_new_preset(tmp_path):
    path = stage(tmp_path, slug="future", version=3, kind="integration", agent_operation_grants=["future.operation"])
    original = path.read_bytes()
    migrate(tmp_path)
    assert path.read_bytes() == original
    assert not backup(tmp_path).exists()


def test_migration_preserves_ciphertext_and_key_and_backs_up_original(tmp_path):
    path = stage(tmp_path)
    original = path.read_bytes()
    secret = b"sentinel-do-not-write-plaintext"
    enc = tmp_path / "creds" / "gmail_example.enc"
    enc.write_bytes(b"not-decryptable" + secret)
    key = tmp_path / ".master-key"
    key.write_bytes(b"k" * 32)
    migrate(tmp_path)
    assert enc.read_bytes() == b"not-decryptable" + secret
    assert key.read_bytes() == b"k" * 32
    assert backup(tmp_path).read_bytes() == original
    for file in (path, backup(tmp_path)):
        assert secret not in file.read_bytes()
        assert file.stat().st_mode & 0o777 == 0o600
    assert not list(tmp_path.rglob("*.tmp"))


def test_partial_failure_retries_without_replacing_original_backups(tmp_path):
    first = stage(tmp_path, "a")
    second = stage(tmp_path, "b")
    originals = {p.stem: p.read_bytes() for p in (first, second)}
    blocker = second.with_suffix(".meta.tmp")
    blocker.mkdir()
    with pytest.raises(OSError):
        migrate(tmp_path)
    assert json.loads(first.read_text())["version"] == 3
    assert json.loads(second.read_text())["version"] == 2
    blocker.rmdir()
    migrate(tmp_path)
    snapshot = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    migrate(tmp_path)
    assert snapshot == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    for iid, original in originals.items():
        assert backup(tmp_path, iid).read_bytes() == original


@pytest.mark.parametrize("overrides", [
    {"version": 99}, {"slug": "unknown"}, {"permissions": {"email": "invalid"}},
    {"password": "must-not-be-copied"},
])
def test_invalid_metadata_is_not_backed_up(tmp_path, overrides):
    path = stage(tmp_path, **overrides)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="Cannot migrate connection metadata") as caught:
        migrate(tmp_path)
    assert "must-not-be-copied" not in str(caught.value)
    assert path.read_bytes() == original
    assert not backup(tmp_path).exists()
