"""Interactive OAuth setup over HTTP: consent, commit, cancellation and shutdown.

Google sign-in runs end to end through the start, callback, status and cancel
routes. Only the Google SDK's ``Flow`` and the connection supervisor are fakes.
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from google_auth_oauthlib.flow import Flow
from integrations import IntegrationError

from tests.unit.server.support import FakeIntegrationService, FakeSupervisor

pytestmark = pytest.mark.unit

OAUTH = "/api/integrations/oauth"
GMAIL = "https://www.googleapis.com/auth/gmail.readonly"


class FakeFlow:
    """Google's installed-app flow; the token exchange waits for ``release``."""

    def __init__(self, release: threading.Event) -> None:
        self.redirect_uri = ""
        self.entered = threading.Event()
        self.release = release
        self.fetch_count = 0
        self.authorize_url: str | None = None
        self.credentials = SimpleNamespace(
            client_id="client-id",
            client_secret="client-secret",
            token="access-token",
            refresh_token="refresh-token",
            token_uri="https://example.test/token",
            scopes=["scope-a"],
            expiry=datetime.now(UTC) + timedelta(hours=1),
        )

    def authorization_url(self, **kwargs):
        self.authorize_url = "https://example.test/authorize?" + urlencode({
            "state": kwargs["state"], "redirect_uri": self.redirect_uri, "response_type": "code",
            "code_challenge_method": "S256", "code_challenge": "fixture",
        })
        return self.authorize_url, kwargs["state"]

    def fetch_token(self, *, code: str, timeout: int) -> None:
        assert code == "authorization-code"
        assert timeout == 30
        self.fetch_count += 1
        self.entered.set()
        assert self.release.wait(timeout=2)


class Google:
    """Hands each sign-in attempt a new fake flow."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.release.set()
        self.flows: list[FakeFlow] = []

    def __call__(self, *_args, **_kwargs) -> FakeFlow:
        flow = FakeFlow(self.release)
        self.flows.append(flow)
        return flow

    @property
    def flow(self) -> FakeFlow:
        return self.flows[-1]


@contextmanager
def _google():
    google = Google()
    with patch.object(Flow, "from_client_config", side_effect=google):
        yield google
    google.release.set()


@pytest.fixture
def google():
    with _google() as google:
        yield google


def settings(**overrides) -> dict:
    return {
        "slug": "google_workspace", "user_suffix": "alice", "label": "Google Workspace · alice",
        "client_id": "client-id", "client_secret": "client-secret",
        "scopes": ["openid", GMAIL], "operation_grants": [], **overrides,
    }


def added(args: dict) -> dict:
    return {"id": "google_alice"}


async def start(client, **overrides) -> dict:
    response = await client.post(f"{OAUTH}/start", json=settings(**overrides))
    assert response.status == 200
    return await response.json()


def oauth_state(attempt: dict) -> str:
    return parse_qs(urlsplit(attempt["authorize_url"]).query)["state"][0]


async def deliver(client, attempt: dict, **params):
    query = {"state": oauth_state(attempt), "code": "authorization-code"} | params
    return await client.get(f"{OAUTH}/callback", params={k: v for k, v in query.items() if v is not None})


async def status(client, attempt: dict) -> dict:
    response = await client.get(f"{OAUTH}/status/{attempt['state']}")
    assert response.status == 200
    return await response.json()


async def finished(client, attempt: dict) -> dict:
    async with asyncio.timeout(2):
        while (current := await status(client, attempt))["status"] in {"pending", "committing"}:
            await asyncio.sleep(0.01)
    return current


async def cancel(client, attempt: dict):
    return await client.delete(f"{OAUTH}/status/{attempt['state']}")



async def test_start_carries_zero_exact_grants_separately_from_scopes(start_server, google):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    attempt = await start(client)
    assert attempt["status"] == "pending"
    assert google.flow.redirect_uri == str(client.make_url(f"{OAUTH}/callback"))
    assert (await deliver(client, attempt)).status == 200
    assert (await finished(client, attempt))["status"] == "success"
    (verb, args), = supervisor.calls
    assert verb == "add"
    assert (args["slug"], args["label"], args["user_suffix"], args["operation_grants"]) == (
        "google_workspace", "Google Workspace · alice", "alice", [],
    )


async def test_reconnect_preserves_identity_and_does_not_overwrite_approvals(start_server, google):
    supervisor = FakeSupervisor(reconnect={"id": "google_workspace_alice"})
    client = await start_server(supervisor=supervisor)
    attempt = await start(client, user_suffix=None, reconnect_id="google_workspace_alice")
    await deliver(client, attempt)
    assert (await finished(client, attempt))["integration_id"] == "google_workspace_alice"
    (verb, args), = supervisor.calls
    assert verb == "reconnect"
    assert set(args) == {"kind", "id", "auth_blob", "discovered_operations"}
    assert (args["kind"], args["id"], args["discovered_operations"]) == ("integration", "google_workspace_alice", [])


async def test_start_rejects_scopes_outside_the_catalog_policy(start_server, google):
    client = await start_server()
    response = await client.post(f"{OAUTH}/start", json=settings(scopes=["https://www.googleapis.com/auth/drive"]))
    assert response.status == 400
    assert (await response.json())["error"]["code"] == "BAD_REQUEST"
    assert google.flows == []


async def test_invalid_handoff_from_the_sdk_fails_the_attempt(start_server, google):
    client = await start_server()
    original = FakeFlow.authorization_url

    def without_pkce(flow, **kwargs):
        url, state = original(flow, **kwargs)
        return url.replace("S256", "plain"), state

    with patch.object(FakeFlow, "authorization_url", without_pkce):
        attempt = await start(client)
    assert attempt["status"] == "error"
    assert attempt["authorize_url"] is None


async def test_handoff_with_too_many_query_fields_fails_the_attempt(start_server, google):
    client = await start_server()
    original = FakeFlow.authorization_url

    def with_extra_fields(flow, **kwargs):
        url, state = original(flow, **kwargs)
        return url + "&" + urlencode({f"extra{n}": "x" for n in range(40)}), state

    with patch.object(FakeFlow, "authorization_url", with_extra_fields):
        attempt = await start(client)
    assert attempt["status"] == "error"
    assert attempt["authorize_url"] is None



@pytest.mark.parametrize(("granted", "requested", "expected"), [
    (["scope-a"], ["scope-a", "scope-b"], "scope-a"),
    ("scope-a", ["scope-a", "scope-b"], "scope-a"),
    (None, ["scope-a"], "scope-a"),
    (None, None, f"openid {GMAIL}"),
])
async def test_saved_scopes_prefer_granted_and_fall_back_only_if_absent(start_server, google, granted, requested, expected):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    attempt = await start(client)
    google.flow.credentials.granted_scopes = granted
    google.flow.credentials.scopes = requested
    await deliver(client, attempt)
    assert (await finished(client, attempt))["status"] == "success"
    assert supervisor.calls[0][1]["auth_blob"]["scopes"] == expected


@pytest.mark.parametrize("granted", [[], ""])
async def test_explicitly_empty_granted_scopes_do_not_restore_requested_scopes(start_server, google, granted):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    attempt = await start(client)
    google.flow.credentials.granted_scopes = granted
    await deliver(client, attempt)
    result = await finished(client, attempt)
    assert result["status"] == "error" and result["error"]["code"] == "AUTH"
    assert supervisor.calls == []


async def test_incomplete_token_response_becomes_a_terminal_auth_error(start_server, google):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    attempt = await start(client)
    google.flow.credentials.refresh_token = None
    await deliver(client, attempt)
    result = await finished(client, attempt)
    assert result["status"] == "error" and result["error"]["code"] == "AUTH"
    assert supervisor.calls == []


async def test_duplicate_callbacks_exchange_an_authorization_code_once(start_server, google):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    google.release.clear()
    attempt = await start(client)
    assert (await deliver(client, attempt)).status == 200
    assert await asyncio.to_thread(google.flow.entered.wait, 1)
    assert (await deliver(client, attempt)).status == 410
    google.release.set()
    assert (await finished(client, attempt))["status"] == "success"
    assert google.flow.fetch_count == 1
    assert len(supervisor.calls) == 1



async def test_cancel_waiting_for_consent_never_commits(start_server, google):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    attempt = await start(client)
    response = await cancel(client, attempt)
    assert (await response.json())["status"] == "cancelled"
    assert (await deliver(client, attempt)).status == 410
    assert supervisor.calls == []


async def test_cancellation_wins_while_token_exchange_is_running(start_server, google):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    google.release.clear()
    attempt = await start(client)
    await deliver(client, attempt)
    assert await asyncio.to_thread(google.flow.entered.wait, 1)
    assert (await (await cancel(client, attempt)).json())["status"] == "cancelled"
    google.release.set()
    await asyncio.sleep(0.05)
    assert supervisor.calls == []


async def test_cancel_during_commit_reports_busy_then_definitive_connection(start_server, google):
    entered, release = asyncio.Event(), asyncio.Event()

    async def commit(args):
        entered.set()
        await release.wait()
        assert args["operation_grants"] == []
        return {"id": "google_created"}

    client = await start_server(supervisor=FakeSupervisor(add=commit))
    attempt = await start(client)
    await deliver(client, attempt)
    await asyncio.wait_for(entered.wait(), 2)
    busy = await cancel(client, attempt)
    assert busy.status == 409
    assert (await busy.json())["error"]["code"] == "BUSY"
    release.set()
    result = await finished(client, attempt)
    assert result == {"state": attempt["state"], "status": "success", "integration_id": "google_created"}
    assert "access-token" not in str(result)


async def test_cancel_after_success_keeps_the_connection(start_server, google):
    client = await start_server(supervisor=FakeSupervisor(add=added))
    attempt = await start(client)
    await deliver(client, attempt)
    done = await finished(client, attempt)
    response = await cancel(client, attempt)
    assert response.status == 200
    assert await response.json() == done


async def test_success_is_visible_before_discovery_refresh_and_survives_its_failure(start_server, google):
    loaded, refreshing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class SlowDiscovery(FakeIntegrationService):
        calls = 0

        async def list_connections(self):
            self.calls += 1
            loaded.set()
            if self.calls > 1:
                refreshing.set()
                await release.wait()
                raise IntegrationError("secret cache failure")
            return []

    client = await start_server(supervisor=FakeSupervisor(add=added), integrations=SlowDiscovery())
    await asyncio.wait_for(loaded.wait(), 2)
    attempt = await start(client)
    await deliver(client, attempt)
    await asyncio.wait_for(refreshing.wait(), 2)
    assert await status(client, attempt) == {"state": attempt["state"], "status": "success", "integration_id": "google_alice"}
    release.set()
    await asyncio.sleep(0.05)
    current = await status(client, attempt)
    assert current["status"] == "success" and "error" not in current


@pytest.mark.parametrize("error,expected", [("access_denied", "denied"), ("server_error", "error")])
async def test_provider_error_is_sanitized_and_never_committed(start_server, google, error, expected):
    supervisor = FakeSupervisor(add=added)
    client = await start_server(supervisor=supervisor)
    attempt = await start(client)
    response = await deliver(client, attempt, code=None, error=error, error_description="secret")
    assert response.status == 200
    result = await finished(client, attempt)
    assert result["status"] == expected
    assert "secret" not in str(result)
    assert supervisor.calls == []


@pytest.mark.parametrize("reconnect", [False, True])
async def test_save_timeout_reports_unknown_outcome_without_retrying(start_server, google, reconnect):
    supervisor = FakeSupervisor(add=TimeoutError("private supervisor details"), reconnect=TimeoutError("private"))
    client = await start_server(supervisor=supervisor)
    attempt = await start(client, **({"user_suffix": None, "reconnect_id": "existing"} if reconnect else {}))
    await deliver(client, attempt)
    result = await finished(client, attempt)
    assert result["status"] == "error"
    assert result["error"]["code"] == "SAVE_UNCONFIRMED"
    assert "may have been saved" in result["error"]["message"]
    assert "Check Integrations" in result["error"]["message"]
    assert "private" not in str(result)
    assert "integration_id" not in result
    assert [verb for verb, _args in supervisor.calls] == ["reconnect" if reconnect else "add"]
    assert await (await cancel(client, attempt)).json() == result



async def test_apps_do_not_share_attempts(start_server, google):
    first = await start_server()
    second = await start_server()
    attempt = await start(first)
    assert (await second.get(f"{OAUTH}/status/{attempt['state']}")).status == 404
    assert (await deliver(second, attempt)).status == 410


async def test_active_attempt_limit_releases_slot_after_cancellation(start_server, google):
    client = await start_server()
    attempts = [await start(client) for _ in range(32)]
    refused = await client.post(f"{OAUTH}/start", json=settings())
    assert refused.status == 400
    assert "sign-ins in progress" in (await refused.json())["error"]["message"]
    await cancel(client, attempts[0])
    assert (await start(client))["status"] == "pending"


async def test_finished_attempts_remain_pollable_without_blocking_new_sign_ins(start_server, google):
    client = await start_server()
    attempts = []
    for _ in range(34):
        attempt = await start(client)
        await cancel(client, attempt)
        attempts.append(attempt)
    assert {(await status(client, attempt))["status"] for attempt in attempts} == {"cancelled"}


async def test_shutdown_cancels_consent_but_drains_inflight_commit(start_server, google):
    entered, release = asyncio.Event(), asyncio.Event()
    committed = []

    async def commit(args):
        entered.set()
        await release.wait()
        committed.append(args["user_suffix"])
        return {"id": "created"}

    client = await start_server(supervisor=FakeSupervisor(add=commit))
    await start(client, user_suffix="waiting")
    saving = await start(client, user_suffix="saving")
    await deliver(client, saving)
    await asyncio.wait_for(entered.wait(), 2)
    close = asyncio.create_task(client.close())
    await asyncio.sleep(0.05)
    assert not close.done()
    release.set()
    await asyncio.wait_for(close, 5)
    assert committed == ["saving"]



async def test_callback_page_is_not_cached_and_does_not_echo_the_query(start_server, google):
    client = await start_server(supervisor=FakeSupervisor(add=added))
    attempt = await start(client)
    response = await deliver(client, attempt)
    body = await response.text()
    assert "received" in body
    assert "authorization-code" not in body and oauth_state(attempt) not in body
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]


async def test_unknown_state_is_no_longer_available(start_server, google):
    client = await start_server()
    response = await client.get(f"{OAUTH}/callback", params={"state": "s" * 40, "code": "late"})
    assert response.status == 410
