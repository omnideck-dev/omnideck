"""The supervisor socket rejects malformed requests before any broker or vault work."""

import pytest

from brokering import BrokerDriver, IntegrationCatalogEntry, CUSTOM_MCP, SupervisorError, call_supervisor
from supervisor import Supervisor

CATALOG = {
    "mcp": IntegrationCatalogEntry("mcp", "MCP", "", "Custom", CUSTOM_MCP.driver),
    "missing": IntegrationCatalogEntry(
        "missing", "Missing", "", "Test",
        BrokerDriver(id="test.missing", command=("omnideck-command-that-does-not-exist",), env_injection={"token": "TOKEN"}),
    ),
}


@pytest.fixture
async def supervisor(tmp_path):
    sup = Supervisor(
        vault_dir=tmp_path / "vault", app_sock_path=tmp_path / "app.sock",
        sockets_dir=tmp_path / "sockets", host_paths={}, catalog=CATALOG,
    )
    await sup.start()
    try:
        yield sup
    finally:
        await sup.stop()


async def rejected(sup, verb, **args):
    with pytest.raises(SupervisorError) as caught:
        await call_supervisor(verb, args, app_sock_path=sup.app_sock_path)
    return caught.value


def vault_is_empty(sup):
    return not [path for path in sup.vault_dir.rglob("*") if path.is_file() and path.name != ".master-key"]


@pytest.mark.parametrize("verb", ["add", "update"])
@pytest.mark.parametrize("legacy", [{"permissions": {"email": "rw"}}, {"write_allowed": True}])
async def test_old_policy_requests_require_refresh(supervisor, verb, legacy):
    error = await rejected(supervisor, verb, id="gmail_example", slug="missing", label="x", auth_blob={}, **legacy)
    assert error.code == "BAD_REQUEST"
    assert "Refresh the app, then try again" in error.message
    assert vault_is_empty(supervisor)


@pytest.mark.parametrize("verb", ["add", "reconnect"])
@pytest.mark.parametrize("auth_blob", [None, [], {"token": None}, {"token": {"secret": "hidden-secret"}}])
async def test_invalid_authentication_is_rejected(supervisor, verb, auth_blob):
    error = await rejected(supervisor, verb, id="missing", slug="missing", label="x", auth_blob=auth_blob)
    assert error.code == "BAD_REQUEST"
    assert "hidden-secret" not in error.message
    assert vault_is_empty(supervisor)


@pytest.mark.parametrize("verb", ["add", "reconnect"])
@pytest.mark.parametrize("payload", [
    {"auth_blob": {"discovered_operations": "[]"}},
    {"auth_blob": {}, "discovered_operations": [{"id": "invalid"}]},
])
async def test_invalid_or_legacy_tool_catalog_is_rejected(supervisor, verb, payload):
    error = await rejected(supervisor, verb, id="mcp_work", slug="mcp", label="Work", **payload)
    assert error.code == "BAD_REQUEST"
    assert vault_is_empty(supervisor)


@pytest.mark.parametrize("args", [
    {"user_suffix": 42},
    {"user_suffix": ""},
    {"operation_grants": "test.value.get"},
    {"operation_grants": [1]},
    {"label": None},
])
async def test_add_rejects_malformed_fields(supervisor, args):
    request = {"slug": "missing", "user_suffix": "alice", "label": "x", "auth_blob": {}, "operation_grants": [], **args}
    assert (await rejected(supervisor, "add", **request)).code == "BAD_REQUEST"
    assert vault_is_empty(supervisor)


async def test_unknown_verb_and_list_kind_are_rejected(supervisor):
    assert (await rejected(supervisor, "explode")).code == "BAD_REQUEST"
    assert (await rejected(supervisor, "list", kind="other")).code == "BAD_REQUEST"


async def test_broker_start_failure_is_reported_and_rolled_back(supervisor):
    error = await rejected(supervisor, "add", slug="missing", label="x", auth_blob={"token": "secret"}, operation_grants=[])
    assert error.code == "UPSTREAM"
    assert "secret" not in error.message
    assert vault_is_empty(supervisor)
    listed = await call_supervisor("list", {}, app_sock_path=supervisor.app_sock_path)
    assert listed["connections"] == []
