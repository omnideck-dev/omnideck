"""OAuth over real HTTP, including supervisor-owned Google token refresh.

Only the external authorization/token endpoints and local storage paths are
substituted. The Google OAuth library, callback state machine, supervisor RPC,
credential encryption, scope mapping, and broker startup are production code.
"""

import asyncio
import base64
import hashlib
from urllib.parse import urlencode

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from brokering import IntegrationAuthFailed, IntegrationError, IntegrationPermissionDenied, call_broker, call_supervisor
from supervisor import Supervisor
from brokering import STANDARD_INTEGRATIONS
from tests.integration.supervisor.support import broker_pid

READ = "https://www.googleapis.com/auth/gmail.readonly"
MODIFY = "https://www.googleapis.com/auth/gmail.modify"
ID = "google_workspace_local"


@pytest.fixture
async def oauth_provider(monkeypatch):
    state = {
        "scopes": [READ, MODIFY],
        "expires_in": 3600,
        "calls": [],
        "reject_refresh": False,
        "reject_exchange": False,
        "deny": False,
        "pause_exchange": False,
        "entered": asyncio.Event(),
        "release": asyncio.Event(),
    }

    async def authorize(request):
        assert request.query["code_challenge_method"] == "S256"
        state["challenge"] = request.query["code_challenge"]
        query = {"state": request.query["state"]}
        query.update({"error": "access_denied"} if state["deny"] else {"code": "local-code"})
        raise web.HTTPFound(request.query["redirect_uri"] + "?" + urlencode(query))

    async def token(request):
        body = await request.post()
        state["calls"].append(body["grant_type"])
        if body["grant_type"] == "authorization_code":
            if state["reject_exchange"]:
                return web.json_response({"error": "invalid_grant"}, status=400)
            assert body["code"] == "local-code"
            challenge = base64.urlsafe_b64encode(hashlib.sha256(body["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            assert challenge == state["challenge"]
            if state["pause_exchange"]:
                state["entered"].set()
                await asyncio.wait_for(state["release"].wait(), timeout=10)
        else:
            assert body["refresh_token"] == "local-refresh"
            if state["reject_refresh"]:
                return web.json_response({"error": "invalid_grant"}, status=400)
        return web.json_response(
            {
                "access_token": "local-access",
                "refresh_token": "local-refresh",
                "token_type": "Bearer",
                "expires_in": state["expires_in"],
                "scope": " ".join(state["scopes"]),
            }
        )

    app = web.Application()
    app.router.add_get("/authorize", authorize)
    app.router.add_post("/token", token)
    async with TestServer(app) as server:
        monkeypatch.setenv("OAUTHLIB_INSECURE_TRANSPORT", "1")
        state["endpoints"] = (str(server.make_url("/authorize")), str(server.make_url("/token")))
        yield state


async def connections(supervisor):
    return (await call_supervisor("list", {}, app_sock_path=supervisor.app_sock_path))["connections"]


async def saved_connections(supervisor, oauth_provider):
    """List what a second supervisor reloads from the same vault after the first one stops."""
    await supervisor.stop()
    reloaded = Supervisor(
        vault_dir=supervisor.vault_dir, app_sock_path=supervisor.app_sock_path,
        sockets_dir=supervisor.sockets_dir, host_paths=supervisor.host_paths, catalog=supervisor.catalog,
        google_token_endpoints=frozenset({oauth_provider["endpoints"][1]}),
    )
    await reloaded.start()
    try:
        return await connections(reloaded)
    finally:
        await reloaded.stop()


async def authorize(client, *, reconnect=False):
    body = {
        "slug": "google_workspace",
        "label": "Local Google",
        "client_id": "local-client",
        "client_secret": "local-secret",
        "scopes": [READ, MODIFY],
        "operation_grants": [],
    }
    body.update({"reconnect_id": ID} if reconnect else {"user_suffix": "local"})
    started = await client.post("/api/integrations/oauth/start", json=body)
    assert started.status == 200, await started.text()
    flow = await started.json()
    # Follow the external redirect back through the real callback HTTP route.
    response = await client.session.get(flow["authorize_url"])
    await response.read()
    async with asyncio.timeout(10):
        while True:
            status = await (await client.get(f"/api/integrations/oauth/status/{flow['state']}")).json()
            if status["status"] not in {"pending", "committing"}:
                return status
            await asyncio.sleep(.01)


async def test_oauth_reconnect_updates_choices_without_revoking_saved_grants(integration_app, oauth_provider, monkeypatch):
    monkeypatch.setenv("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    async with integration_app({entry.slug: entry for entry in STANDARD_INTEGRATIONS}, google_endpoints=oauth_provider["endpoints"]) as h:
        status = await authorize(h.client)
        assert status["status"] == "success", status
        record_socket = (await connections(h.supervisor))[0]["socket"]
        pid = broker_pid(record_socket)
        listed = await (await h.client.get("/api/integrations")).json()
        record = listed["connections"][0]
        assert record["id"] == ID
        assert record["operation_grants"] == []
        assert "email.messages.send" in record["available_operation_ids"]
        saved = await h.client.patch(
            f"/api/integrations/{ID}",
            json={
                "operation_grants": ["email.messages.get", "email.messages.send"],
            },
        )
        assert saved.status == 200, await saved.text()

        # Consent grants only READ even though the reconnect requested both.
        oauth_provider["scopes"] = [READ]
        assert (await authorize(h.client, reconnect=True))["status"] == "success"
        assert broker_pid(record_socket) == pid
        listed = await (await h.client.get("/api/integrations")).json()
        assert len(listed["connections"]) == 1
        record = listed["connections"][0]
        assert record["id"] == ID
        assert "email.messages.send" not in record["available_operation_ids"]
        selected = ["email.messages.get", "email.messages.send"]
        assert record["operation_grants"] == selected
        assert "email.messages.send" not in {op["id"] for op in record["operations"]}
        # Reaches argument validation, proving the broker received the saved
        # send grant. Empty args avoid any request to Google's actual API.
        with pytest.raises(IntegrationError, match="BAD_REQUEST"):
            await call_broker(ID, "email.messages.send", {}, app_sock_path=h.supervisor.app_sock_path)
        # Explicit configuration still accepts only scope-available choices.
        saved = await h.client.patch(
            f"/api/integrations/{ID}", json={"operation_grants": selected},
        )
        assert saved.status == 200, await saved.text()
        assert (await saved.json())["operation_grants"] == ["email.messages.get"]
        with pytest.raises(IntegrationPermissionDenied):
            await call_broker(ID, "email.messages.send", {}, app_sock_path=h.supervisor.app_sock_path)
        assert oauth_provider["calls"].count("authorization_code") == 2
        # Fresh server/_setup/reconnect tokens do not need redundant renewal.
        assert oauth_provider["calls"].count("refresh_token") == 0
        saved = await saved_connections(h.supervisor, oauth_provider)
        assert [record["operation_grants"] for record in saved] == [["email.messages.get"]]


async def test_rejected_runtime_refresh_requires_reconnect_without_losing_saved_credentials(integration_app, oauth_provider):
    # One-second tokens expire before the agent's next call.
    oauth_provider["expires_in"] = 1
    async with integration_app({entry.slug: entry for entry in STANDARD_INTEGRATIONS}, google_endpoints=oauth_provider["endpoints"]) as h:
        assert (await authorize(h.client))["status"] == "success"
        await asyncio.sleep(1.2)
        oauth_provider["reject_refresh"] = True
        with pytest.raises(IntegrationAuthFailed):
            await call_broker(ID, "email.messages.send", {}, app_sock_path=h.supervisor.app_sock_path)
        [record] = await connections(h.supervisor)
        assert record["state"] == "broken" and record["socket"] is None
        oauth_provider["reject_refresh"] = False
        oauth_provider["expires_in"] = 3600
        # The rejected renewal kept the saved refresh token; a restart renews with it.
        assert [saved["state"] for saved in await saved_connections(h.supervisor, oauth_provider)] == ["running"]


async def test_rejected_runtime_refresh_recovers_through_reconnect(integration_app, oauth_provider):
    oauth_provider["expires_in"] = 1
    async with integration_app({entry.slug: entry for entry in STANDARD_INTEGRATIONS}, google_endpoints=oauth_provider["endpoints"]) as h:
        assert (await authorize(h.client))["status"] == "success"
        await asyncio.sleep(1.2)
        oauth_provider["reject_refresh"] = True
        with pytest.raises(IntegrationAuthFailed):
            await call_broker(ID, "email.messages.send", {}, app_sock_path=h.supervisor.app_sock_path)
        oauth_provider["reject_refresh"] = False
        oauth_provider["expires_in"] = 3600
        assert (await authorize(h.client, reconnect=True))["status"] == "success"
        assert [record["state"] for record in await connections(h.supervisor)] == ["running"]


@pytest.mark.parametrize("failure", ["deny", "reject_exchange"])
async def test_oauth_failure_leaves_no_registered_or_persisted_connection(
    integration_app,
    oauth_provider,
    failure,
):
    oauth_provider[failure] = True
    async with integration_app({entry.slug: entry for entry in STANDARD_INTEGRATIONS}, google_endpoints=oauth_provider["endpoints"]) as h:
        status = await authorize(h.client)
        assert status["status"] == ("denied" if failure == "deny" else "error")
        if failure == "reject_exchange":
            assert status["error"]["code"] == "AUTH"
        assert (await (await h.client.get("/api/integrations")).json())["connections"] == []
        assert await saved_connections(h.supervisor, oauth_provider) == []


async def test_cancel_during_real_token_exchange_prevents_late_registration(integration_app, oauth_provider):
    oauth_provider["pause_exchange"] = True
    async with integration_app({entry.slug: entry for entry in STANDARD_INTEGRATIONS}, google_endpoints=oauth_provider["endpoints"]) as h:
        response = await h.client.post(
            "/api/integrations/oauth/start",
            json={
                "slug": "google_workspace",
                "label": "Local Google",
                "user_suffix": "local",
                "client_id": "local-client",
                "client_secret": "local-secret",
                "scopes": [READ, MODIFY],
                "operation_grants": [],
            },
        )
        assert response.status == 200
        flow = await response.json()
        callback = asyncio.create_task(h.client.session.get(flow["authorize_url"]))
        try:
            await asyncio.wait_for(oauth_provider["entered"].wait(), timeout=5)
            cancelled = await h.client.delete(f"/api/integrations/oauth/status/{flow['state']}")
            assert (await cancelled.json())["status"] == "cancelled"
        finally:
            oauth_provider["release"].set()
            completed = await asyncio.wait_for(callback, timeout=5)
            await completed.read()
        assert (await (await h.client.get("/api/integrations")).json())["connections"] == []
        assert await saved_connections(h.supervisor, oauth_provider) == []
        assert oauth_provider["calls"] == ["authorization_code"]
