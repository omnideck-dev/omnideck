"""Grant dispatch and private control through a real test broker process."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.integration.broker_runtime.broker_process import BrokerProcess, encode, running_broker, start_broker

MODULE = "brokers._test_broker"
GET, SET = "test.value.get", "test.value.set"
ENV = {"TEST_TOKEN": "good", "TEST_EXPECTED_TOKEN": "good", "TEST_INITIAL_VALUE": "initial"}


def error_code(response: dict) -> str:
    return response["error"]["code"]


async def send_without_reply(broker: BrokerProcess, frame: dict) -> None:
    assert broker.proc.stdin is not None
    broker.proc.stdin.write(encode(frame))
    await broker.proc.stdin.drain()


def prepare(update_id: str, token: str) -> dict:
    return {"command": "prepare_credentials", "id": update_id, "credentials": {
        "TEST_TOKEN": token, "TEST_EXPECTED_TOKEN": "good", "TEST_INITIAL_VALUE": "ignored",
    }}


async def test_granted_operations_share_state_and_each_is_enforced(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET, SET], env=ENV) as broker:
        assert (await broker.call(GET))["result"] == {"value": "initial"}
        assert (await broker.call(SET, {"value": "changed"}))["result"] == {"value": "changed"}
        assert (await broker.call(GET))["result"] == {"value": "changed"}

    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        denied = await broker.call(SET, {"value": "changed"})
        assert error_code(denied) == "PERMISSION_DENIED"
        assert (await broker.call(GET))["result"] == {"value": "initial"}


@pytest.mark.parametrize("operation_id,message", [
    ("get_test_value", "unknown operation: get_test_value"),
    ("unknown", "unknown operation: unknown"),
    ("email.messages.send", "operation not implemented: email.messages.send"),
])
async def test_noncanonical_and_unimplemented_operations_are_rejected_even_if_granted(
    tmp_path: Path, operation_id: str, message: str,
) -> None:
    async with running_broker(MODULE, tmp_path, grants=[operation_id], env=ENV) as broker:
        response = await broker.call(operation_id)
    assert response["error"] == {"code": "BAD_REQUEST", "message": message}


async def test_grant_check_precedes_handler_lookup(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, env=ENV) as broker:
        assert error_code(await broker.call("email.messages.send")) == "PERMISSION_DENIED"


async def test_set_rejects_an_empty_value(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[SET], env=ENV) as broker:
        response = await broker.call(SET, {"value": ""})
    assert error_code(response) == "BAD_REQUEST"
    assert "non-empty string" in response["error"]["message"]


async def test_grant_updates_apply_to_later_calls(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        assert await broker.control({"grants": [SET, GET]}) == {"grants": [GET, SET]}
        assert (await broker.call(SET, {"value": "granted"}))["result"] == {"value": "granted"}
        assert await broker.control({"grants": []}) == {"grants": []}
        assert error_code(await broker.call(GET)) == "PERMISSION_DENIED"


async def test_startup_with_rejected_token_exits_with_auth_code(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="code 77"):
        await start_broker(MODULE, tmp_path, env={**ENV, "TEST_TOKEN": "wrong"})


async def test_prepared_credentials_activate_once_by_matching_id(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        reply = await broker.control(prepare("one", "good"))
        assert reply == {"command": "prepare_credentials", "id": "one", "status": "ok"}
        assert (await broker.call(GET))["result"] == {"value": "initial"}
        assert await broker.control({"command": "activate_credentials", "id": "one"}) == {
            "command": "activate_credentials", "id": "one", "status": "ok",
        }
        assert (await broker.call(GET))["result"] == {"value": "initial"}
        await send_without_reply(broker, {"command": "activate_credentials", "id": "one"})
        assert await broker.wait() != 0


async def test_activate_with_wrong_id_fails_closed(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        await broker.control(prepare("one", "good"))
        await send_without_reply(broker, {"command": "activate_credentials", "id": "wrong"})
        assert await broker.wait() != 0


async def test_rejected_preparation_is_secret_safe_and_keeps_the_broker_usable(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        reply = await broker.control(prepare("one", "secret-wrong-token"))
        assert reply == {"command": "prepare_credentials", "id": "one", "status": "rejected", "code": "AUTH"}
        assert "secret" not in str(reply)
        assert (await broker.call(GET))["result"] == {"value": "initial"}
        assert await broker.control({"grants": [GET]}) == {"grants": [GET]}
        assert (await broker.control(prepare("two", "good")))["status"] == "ok"


async def test_discarded_candidate_allows_a_new_preparation(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        await broker.control(prepare("one", "good"))
        assert await broker.control({"command": "discard_credentials", "id": "one"}) == {
            "command": "discard_credentials", "id": "one", "status": "ok",
        }
        assert (await broker.control(prepare("two", "good")))["status"] == "ok"
        assert (await broker.control({"command": "activate_credentials", "id": "two"}))["status"] == "ok"
        assert (await broker.call(GET))["result"] == {"value": "initial"}


async def test_grant_update_while_credentials_are_pending_fails_closed(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        await broker.control(prepare("one", "good"))
        await send_without_reply(broker, {"grants": [GET]})
        assert await broker.wait() != 0


async def test_parent_loss_stops_the_broker(tmp_path: Path) -> None:
    async with running_broker(MODULE, tmp_path, grants=[GET], env=ENV) as broker:
        broker.proc.stdin.close()
        assert await broker.wait() == 1
