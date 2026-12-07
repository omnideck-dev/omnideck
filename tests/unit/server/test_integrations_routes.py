"""The ``/api/integrations`` routes.

Covers how the add route derives a connection's id suffix, the split between
integrations and model providers, and the arguments each route sends to the
supervisor.
"""

from __future__ import annotations

import pytest

from tests.unit.server.support import FakeSupervisor

pytestmark = pytest.mark.unit


def _supervisor_ok(integration_id: str, slug: str) -> dict:
    """Minimal supervisor add response."""
    return {
        "id": integration_id,
        "slug": slug,
        "label": "Test",
        "permissions": {},
        "max_access": {},
        "capabilities": [],
        "state": "running",
        "socket": f"/run/cvault/{integration_id}.sock",
    }


async def _added_suffix(start_server, body: dict) -> str | None:
    supervisor = FakeSupervisor(add=_supervisor_ok("test_x", body["slug"]))
    client = await start_server(supervisor=supervisor)
    response = await client.post("/api/integrations", json=body)
    assert response.status == 201
    (verb, args), = supervisor.calls
    assert verb == "add"
    return args.get("user_suffix")


@pytest.mark.parametrize("email,suffix", [
    ("alice@example.com", "alice"),
    ("Alice@Example.com", "alice"),
    ("alice.smith+work@x.com", "alice-smith-work"),
    ("a..b@x.com", "a-b"),
    ("-alice-@x.com", "alice"),
    ("alice_smith-2@x.com", "alice_smith-2"),
    ("a" * 100 + "@x.com", "a" * 48),
    ("noatsign", "noatsign"),
])
async def test_email_local_part_becomes_the_suffix(start_server, email, suffix) -> None:
    body = {"slug": "icloud", "label": "iCloud", "auth_blob": {"email": email, "password": "secret"}}
    assert await _added_suffix(start_server, body) == suffix


@pytest.mark.parametrize("auth_blob", [
    {"email": "++@x.com"}, {"api_key": "sk-..."}, {}, {"email": 123}, None, "not a dict",
])
async def test_without_a_usable_email_the_label_becomes_the_suffix(start_server, auth_blob) -> None:
    body = {"slug": "test", "label": "Local Test", "auth_blob": auth_blob}
    assert await _added_suffix(start_server, body) == "local-test"


@pytest.mark.parametrize("slug", ["llm_openai", "llm_anthropic", "llm_openrouter"])
async def test_model_provider_is_rejected_by_integrations_api(start_server, slug: str) -> None:
    client = await start_server()
    resp = await client.post("/api/integrations", json={"slug": slug, "label": "Provider", "auth_blob": {"api_key": "sk-test"}})
    assert resp.status == 400
    assert "providers api" in (await resp.json())["error"]["message"].lower()


async def test_non_llm_add_is_an_integration_with_its_grants(start_server) -> None:
    supervisor = FakeSupervisor(add=_supervisor_ok("icloud_alice", "icloud"))
    client = await start_server(supervisor=supervisor)
    resp = await client.post("/api/integrations", json={
        "slug": "icloud", "label": "iCloud",
        "auth_blob": {"email": "alice@example.com", "password": "secret"},
        "operation_grants": ["email.messages.send"],
    })
    assert resp.status == 201
    args = supervisor.calls[0][1]
    assert args["kind"] == "integration"
    assert args["user_suffix"] == "alice"


async def test_list_requests_only_integration_domain(start_server) -> None:
    supervisor = FakeSupervisor(list={"connections": []})
    client = await start_server(supervisor=supervisor)
    response = await client.get("/api/integrations")
    assert response.status == 200
    assert await response.json() == {"connections": []}
    assert supervisor.calls == [("list", {"kind": "integration"})]


async def test_update_accepts_operation_ids_and_rejects_mixed_legacy_policy(start_server) -> None:
    supervisor = FakeSupervisor(update=_supervisor_ok("gmail_alice", "gmail") | {
        "operation_grants": ["email.messages.search"],
        "available_operation_ids": ["email.messages.search"],
    })
    client = await start_server(supervisor=supervisor)
    mixed = await client.patch("/api/integrations/gmail_alice", json={
        "operation_grants": ["email.messages.search"], "permissions": {"email": "r"},
    })
    assert mixed.status == 400
    assert supervisor.calls == []
    response = await client.patch("/api/integrations/gmail_alice", json={"operation_grants": ["email.messages.search"]})
    assert response.status == 200
    assert supervisor.calls[0][1]["operation_grants"] == ["email.messages.search"]


async def test_reconnect_forwards_only_the_existing_id_and_new_credentials(start_server) -> None:
    supervisor = FakeSupervisor(reconnect=_supervisor_ok("gmail_alice", "gmail") | {
        "operation_grants": ["email.messages.search"],
        "available_operation_ids": ["email.messages.search"],
    })
    client = await start_server(supervisor=supervisor)
    response = await client.post("/api/integrations/gmail_alice/reconnect", json={
        "auth_blob": {"email": "alice@example.com", "password": "new-secret"},
    })
    assert response.status == 200
    assert supervisor.calls == [("reconnect", {
        "id": "gmail_alice",
        "kind": "integration",
        "auth_blob": {"email": "alice@example.com", "password": "new-secret"},
    })]


async def test_catalog_projection_does_not_expose_driver_commands_or_secret_bindings(start_server) -> None:
    client = await start_server()
    payload = await (await client.get("/api/integrations/catalog")).json()
    assert payload["integrations"]
    assert all("driver" not in entry for entry in payload["integrations"])
    assert all("env_injection" not in entry for entry in payload["integrations"])
    assert all(entry["description"] for entry in payload["integrations"])
    assert all(entry["category"] for entry in payload["integrations"])
    assert any(
        operation["id"] == "http.request"
        for entry in payload["integrations"]
        for operation in entry["operations"]
    )
    google = next(entry for entry in payload["integrations"] if entry["id"] == "google_workspace")
    assert {group["id"] for group in google["operation_groups"]} == {"email", "calendar", "drive", "contacts"}
    http = next(entry for entry in payload["integrations"] if entry["id"] == "http")
    assert "operation_groups" not in http
