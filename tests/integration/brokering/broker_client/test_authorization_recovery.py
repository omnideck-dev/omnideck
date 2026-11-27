"""A rejected broker token triggers one renewal and never replays the operation."""

import pytest

from brokering import IntegrationAuthFailed, IntegrationError, call_broker
from tests.integration.brokering.broker_client.fake_sockets import error, fake_socket, result

GUIDANCE = "Check the service before retrying"


@pytest.mark.parametrize("renewal,notice", [
    ("renewed", "Authorization was renewed."),
    ("newer", "Newer authorization is already available."),
    ("failed", "Authorization could not be renewed."),
])
async def test_auth_rejection_renews_once_without_replaying(tmp_path, renewal, notice):
    calls, renewals = [], []

    async def broker(verb, args):
        calls.append(verb)
        return error("AUTH", "Access token rejected")

    async def supervisor(verb, args):
        if verb == "resolve":
            return result({"socket": str(tmp_path / "broker.sock"), "authorization_generation": "generation"})
        assert verb == "renew_authorization"
        renewals.append(args)
        if renewal == "failed":
            return error("AUTH", "private token response")
        return result({"renewed": renewal == "renewed"})

    async with fake_socket(tmp_path / "broker.sock", broker), fake_socket(tmp_path / "app.sock", supervisor):
        with pytest.raises(IntegrationError) as caught:
            await call_broker("google", "email.messages.send", {}, app_sock_path=tmp_path / "app.sock")
    message = str(caught.value)
    assert calls == ["email.messages.send"]
    assert renewals == [{"id": "google", "generation": "generation"}]
    assert notice in message
    assert "The operation was not retried" in message
    assert GUIDANCE in message
    assert "private token response" not in message


async def test_auth_rejection_without_generation_is_an_auth_failure(tmp_path):
    async def broker(verb, args):
        return error("AUTH", "upstream rejected credentials")

    async def supervisor(verb, args):
        assert verb == "resolve"
        return result({"socket": str(tmp_path / "broker.sock")})

    async with fake_socket(tmp_path / "broker.sock", broker), fake_socket(tmp_path / "app.sock", supervisor):
        with pytest.raises(IntegrationAuthFailed, match="upstream rejected credentials"):
            await call_broker("gmail_personal", "email.messages.get", {}, app_sock_path=tmp_path / "app.sock")


@pytest.mark.parametrize("code", ["PERMISSION_DENIED", "UPSTREAM"])
async def test_non_auth_failures_never_trigger_renewal(tmp_path, code):
    verbs = []

    async def broker(verb, args):
        return error(code, "failure")

    async def supervisor(verb, args):
        verbs.append(verb)
        return result({"socket": str(tmp_path / "broker.sock"), "authorization_generation": "generation"})

    async with fake_socket(tmp_path / "broker.sock", broker), fake_socket(tmp_path / "app.sock", supervisor):
        with pytest.raises(IntegrationError):
            await call_broker("google", "email.messages.send", {}, app_sock_path=tmp_path / "app.sock")
    assert verbs == ["resolve"]
