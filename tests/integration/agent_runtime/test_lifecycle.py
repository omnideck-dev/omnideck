"""Drive real runtime ownership and agent core scopes through an HTTP channel."""

import asyncio
import json

import pytest

from llm import ChatDelta, ProviderError
from agent_runtime import current_conversation_id

from ._support import SAME_ORIGIN, app_for, assert_lifecycle, call, chat, collect, payloads, reply


@pytest.mark.parametrize("outcome", ["success", "stopped", "error"])
async def test_http_disconnect_replay_control_and_next_turn(harness, aiohttp_client, outcome):
    h = harness
    release = asyncio.Event()

    async def stream(_request):
        yield ChatDelta(content="partial ")
        await release.wait()
        if outcome == "error":
            raise ProviderError("provider unavailable", retryable=False)
        yield ChatDelta(content="tail")
        yield reply("partial tail", calls=[call("datetime_tool")])

    h.profile()
    h.provider.plan("leaf", stream)
    if outcome == "success":
        h.provider.plan("leaf", reply("finished"))
    client = await aiohttp_client(app_for(h), headers=SAME_ORIGIN)
    request = {"conversation_id": "contract", "profile_id": "leaf", "message": "work"}
    initial = await client.post("/api/chat", json=request)
    assert initial.status == 200
    prefix = []
    while True:
        record = json.loads(await asyncio.wait_for(initial.content.readline(), 5))
        prefix.append(record)
        if record["payload"]["type"] == "content":
            break
    root_id = next(r["payload"]["agent_id"] for r in prefix if r["payload"]["type"] == "agent_started")
    run_id = record["run_id"]
    cursor = record["seq"]
    initial.close()
    queued = await client.post("/api/chat", json=request)
    assert queued.status == 202
    nudge_id = (await queued.json())["nudge"]["id"]
    removed = await client.delete(f"/api/chat/nudges/{nudge_id}?conversation_id=contract")
    assert removed.status == 200
    invalid = await client.get(f"/api/chat/runs/{run_id}/events?after=999999")
    assert invalid.status == 400

    resumed = await client.get(f"/api/chat/runs/{run_id}/events?after={cursor}")
    assert resumed.status == 200
    if outcome == "stopped":
        response = await client.post("/api/chat/stop?conversation_id=contract")
        assert response.status == 200
    elif outcome == "success":
        response = await client.post("/api/nudge", json={
            "conversation_id": "contract", "agent_id": root_id, "message": "new priority",
        })
        assert response.status == 200
    release.set()
    tail = [json.loads(line) for line in (await asyncio.wait_for(resumed.text(), 5)).splitlines()]
    records = prefix + tail
    assert [r["seq"] for r in records] == list(range(1, len(records) + 1))
    assert {r["run_id"] for r in records} == {run_id}
    assert len({r["id"] for r in records}) == len(records)
    types = [r["payload"]["type"] for r in records]
    assert types.count("agent_started") == types.count("agent_completed") == types.count("turn_end") == 1
    assert types[-1] == "turn_end"
    completed = next(r["payload"] for r in records if r["payload"]["type"] == "agent_completed")
    assert completed["status"] == outcome
    persisted = h.files.load_events("contract")
    expected_partial = "partial " if outcome == "error" else "partial tail"
    assert [r["content"] for r in persisted if r["type"] == "iteration"][0] == expected_partial
    assert types.count("error") == (1 if outcome == "error" else 0)
    if outcome == "success":
        assert "new priority" in json.dumps(h.provider.requests[-1]["messages"])
        assert len([e for e in persisted if e["type"] == "user_message" and e.get("is_nudge")]) == 1
    assert current_conversation_id() is None
    assert (await client.get(f"/api/chat/runs/{run_id}/events")).status == 404

    # The same conversation must be usable after every terminal outcome. This
    # also detects leaked stop signals, observers, or duplicate persistence.
    h.provider.plan("leaf", reply("fresh turn"))
    later = await chat(client, message="continue")
    assert {r["run_id"] for r in later} != {run_id}
    later_types = [r["payload"]["type"] for r in later]
    assert later_types.count("agent_started") == later_types.count("turn_end") == 1
    assert later_types[-1] == "turn_end"
    assert [r["payload"]["status"] for r in later if r["payload"]["type"] == "agent_completed"] == ["success"]
    assert [r["payload"]["agent_name"] for r in later if r["payload"]["type"] == "agent_completed"] == ["LEAF"]
    all_persisted = h.files.load_events("contract")
    assert len({e["id"] for e in all_persisted}) == len(all_persisted)
    assert len([e for e in all_persisted if e["type"] == "agent_completed"]) == 2


@pytest.mark.parametrize("harness", [2], indirect=True)
async def test_parallel_children_overlap_without_crossing_state_or_results(harness):
    h = harness
    h.profile("root", allow_spawn=True)
    entered = {name: asyncio.Event() for name in ("left", "right")}
    release = {name: asyncio.Event() for name in entered}
    right_finished = asyncio.Event()

    def child_stream(name):
        async def stream(_request):
            entered[name].set()
            await release[name].wait()
            yield reply(f"{name} answer")
        return stream

    for name in entered:
        h.skill(name)
        h.profile(name, skills=[name])
        h.provider.plan(name, child_stream(name))
    h.provider.plan("root", reply(calls=[
        call("spawn_agent", profile=name, agent_name=name.upper(), instructions=f"{name} private request")
        for name in entered
    ]), reply("merged"))
    _info, stream = await h.start("root")
    drain = asyncio.create_task(collect(stream))
    async def watch_right():
        async for record in _info.events():
            p = record.event.payload
            if p.type == "agent_completed" and p.agent_name == "RIGHT":
                right_finished.set()
                return
    watcher = asyncio.create_task(watch_right())
    try:
        await asyncio.wait_for(asyncio.gather(*(e.wait() for e in entered.values())), 5)
        # Finish right first; positional pairing would silently swap results.
        release["right"].set()
        await asyncio.wait_for(right_finished.wait(), 5)
        release["left"].set()
        events = [r.event for r in await drain]
    finally:
        for event in release.values():
            event.set()
        await drain
        await watcher
    assert_lifecycle(events, {"ROOT": "success", "LEFT": "success", "RIGHT": "success"})
    children = {p.agent_name: p for p in payloads(events, "agent_started") if p.agent_name != "ROOT"}
    assert children["LEFT"].agent_id != children["RIGHT"].agent_id
    for name, other in (("left", "right"), ("right", "left")):
        request = next(r for r in h.provider.requests if r["model"] == name)
        assert request["agent_id"] == children[name.upper()].agent_id
        assert f"guidance:{name}" in request["messages"][0]["content"]
        assert f"guidance:{other}" not in json.dumps(request["messages"])
        assert f"{other} private request" not in json.dumps(request["messages"])
    spawned = {tc.id: tc.arguments["profile"]
               for p in payloads(events, "iteration") for tc in p.tool_calls}
    assert len(spawned) == 2
    for result in payloads(events, "tool_result"):
        assert result.content == f"{spawned[result.tool_call_id]} answer"
    root_final = next(r for r in reversed(h.provider.requests) if r["model"] == "root")
    assert {m["content"] for m in root_final["messages"] if m["role"] == "tool"} == {"left answer", "right answer"}


async def test_only_idle_descendants_time_out(harness, aiohttp_client):
    h = harness
    h.config.parallel = type(h.config.parallel)(enabled=True, subagent_idle_timeout=0.25)

    async def stream(_request):
        for _ in range(12):
            await asyncio.sleep(0.05)
            yield ChatDelta(content="progress ")
        yield reply("finished")

    async def stalled(_request):
        await asyncio.sleep(1)
        yield reply("late")

    h.profile("root", allow_spawn=True)
    h.profile("child", allow_spawn=True)
    h.profile("busy")
    h.profile("idle")
    h.provider.plan("root",
        reply(calls=[call("spawn_agent", instructions="delegate", profile="child", agent_name="CHILD")]),
        reply("done"),
    )
    h.provider.plan("child",
        reply(calls=[
            call("spawn_agent", instructions="work", profile="busy", agent_name="BUSY"),
            call("spawn_agent", instructions="wait", profile="idle", agent_name="IDLE"),
        ]),
        reply("recovered"),
    )
    h.provider.plan("busy", stream)
    h.provider.plan("idle", stalled)
    client = await aiohttp_client(app_for(h), headers=SAME_ORIGIN)
    records = await chat(client, message="work", profile_id="root")
    ends = [r["payload"] for r in records if r["payload"]["type"] == "agent_completed"]
    assert [(p["agent_name"], p["status"]) for p in ends] == [
        ("IDLE", "error"), ("BUSY", "success"), ("CHILD", "success"), ("ROOT", "success"),
    ]
    child = [r for r in h.provider.requests if r["model"] == "child"][-1]
    results = [m["content"] for m in child["messages"] if m["role"] == "tool"]
    assert "finished" in results
    assert any("IDLE made no progress" in result for result in results)
