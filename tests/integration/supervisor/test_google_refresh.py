"""Google renewal uses real HTTP and persists rotation before broker handoff."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from brokering import SupervisorError
from brokering import STANDARD_INTEGRATIONS
from tests.integration.fake_google import GOOGLE_TOKEN_URI, redirect_google
from tests.integration.supervisor.support import ask, broker_pid, running

SCOPE = "https://www.googleapis.com/auth/gmail.modify"


@pytest.fixture
def token_server(monkeypatch):
    @asynccontextmanager
    async def serve(responses):
        requests = []

        async def token(request):
            requests.append(dict(await request.post()))
            status, body = responses(len(requests))
            return web.json_response(body, status=status)

        app = web.Application()
        app.router.add_post("/token", token)
        async with TestServer(app) as server:
            local = str(server.make_url("/token"))
            redirect_google(monkeypatch, auth_url=local, token_url=local)
            yield GOOGLE_TOKEN_URI, requests, local

    return serve


@asynccontextmanager
async def google_supervisor(tmp_path):
    catalog = {entry.slug: entry for entry in STANDARD_INTEGRATIONS if entry.slug == "google_workspace"}
    async with running(tmp_path, catalog) as sup:
        yield sup


def auth_blob(endpoint, **overrides):
    return {
        "access_token": "old", "refresh_token": "refresh-0", "client_id": "client",
        "client_secret": "never-in-broker", "token_uri": endpoint, "expires_at": "1", "scopes": SCOPE,
        **overrides,
    }


async def add_google(sup, endpoint, **overrides):
    return await ask(
        sup, "add", slug="google_workspace", label="Fixture", operation_grants=["email.messages.send"],
        auth_blob=auth_blob(endpoint, **overrides),
    )


@pytest.mark.parametrize("expiry", [None, 5, 3600])
@pytest.mark.parametrize("rotate", [False, True])
async def test_rotation_and_optional_expiry_are_persisted(tmp_path, token_server, expiry, rotate):
    def respond(count):
        body = {"access_token": f"access-{count}", "token_type": "Bearer"}
        if expiry is not None:
            body["expires_in"] = expiry
        if rotate:
            body["refresh_token"] = f"refresh-{count}"
        return 200, body

    async with token_server(respond) as (endpoint, requests, _local):
        async with google_supervisor(tmp_path) as sup:
            await add_google(sup, endpoint)
            assert requests == [{
                "grant_type": "refresh_token", "refresh_token": "refresh-0",
                "client_id": "client", "client_secret": "never-in-broker",
            }]
            resolved = await ask(sup, "resolve", id="google_workspace")
            assert len(requests) == 1
            assert (await ask(sup, "renew_authorization", id="google_workspace",
                              generation=resolved["authorization_generation"]))["renewed"] is True
            assert len(requests) == 2
            assert requests[1]["refresh_token"] == ("refresh-1" if rotate else "refresh-0")
        async with google_supervisor(tmp_path) as sup:
            await ask(sup, "resolve", id="google_workspace")
            assert len(requests) == 2


async def test_untrusted_endpoint_never_receives_credentials(tmp_path, token_server):
    async with token_server(lambda count: (200, {"access_token": "new"})) as (_endpoint, requests, local):
        async with google_supervisor(tmp_path) as sup:
            with pytest.raises(SupervisorError) as rejected:
                await add_google(sup, local)
            assert rejected.value.code == "AUTH"
            assert requests == []
            assert (await ask(sup, "list"))["connections"] == []


@pytest.mark.parametrize("status,payload", [
    (400, {"error": "invalid_grant", "secret": "never echo"}),
    (200, {"access_token": "new", "expires_in": -1, "secret": "never echo"}),
])
async def test_refresh_failure_is_not_saved_or_exposed(tmp_path, token_server, status, payload):
    async with token_server(lambda count: (status, payload)) as (endpoint, requests, _local):
        async with google_supervisor(tmp_path) as sup:
            with pytest.raises(SupervisorError) as rejected:
                await add_google(sup, endpoint)
            assert "never echo" not in str(rejected.value)
            assert len(requests) == 1
            assert (await ask(sup, "list"))["connections"] == []
            assert not list(sup.vault_dir.rglob("google_workspace*"))


async def test_supervisor_rotates_vault_and_keeps_live_access_only_broker(tmp_path, token_server):
    def respond(count):
        return 200, {"access_token": f"access-{count}", "refresh_token": f"refresh-{count}",
                     "expires_in": 0.001 if count == 1 else 3600}

    async with token_server(respond) as (endpoint, requests, _local):
        async with google_supervisor(tmp_path) as sup:
            added = await add_google(sup, endpoint)
            pid = broker_pid(added["socket"])
            env = Path(f"/proc/{pid}/environ").read_bytes()
            assert b"OAUTH_REFRESH_TOKEN=" not in env
            assert b"OAUTH_CLIENT_SECRET=" not in env
            assert b"never-in-broker" not in env
            assert len(requests) == 1
            await asyncio.sleep(0.01)
            fresh = await ask(sup, "resolve", id="google_workspace")
            assert len(requests) == 2
            assert broker_pid(fresh["socket"]) == pid
            assert (await ask(sup, "resolve", id="google_workspace"))["authorization_generation"] == fresh["authorization_generation"]
            renewals = await asyncio.gather(*(ask(
                sup, "renew_authorization", id="google_workspace", generation=fresh["authorization_generation"],
            ) for _ in range(4)))
            assert sum(result["renewed"] for result in renewals) == 1
            assert len(requests) == 3
            assert [r["refresh_token"] for r in requests] == ["refresh-0", "refresh-1", "refresh-2"]
            assert (await ask(sup, "resolve", id="google_workspace"))["operation_grants"] == ["email.messages.send"]
        async with google_supervisor(tmp_path) as sup:
            await ask(sup, "resolve", id="google_workspace")
            assert len(requests) == 3
