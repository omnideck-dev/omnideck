"""Goal HTTP behavior, including experiment gating and conversation lifecycle."""

from __future__ import annotations

import asyncio
import json
import shutil
from datetime import datetime, timezone

import pytest
from aiohttp import web

from agents import AgentProfile, AgentProfileStore
from goals import GoalStep, GoalStore
from settings import SettingsFile

from tests.unit.goals.support import ask, choose, claim_wake, completed, failed, scheduled, with_plan
from tests.unit.server.held_reply_api import HeldReplyApi
from tests.provider_clients import provider_client
from tests.unit.server.support import ActivityStream, StubProviders

BASE = "/api/conversations/sessions/chat-1/goal"
OBJECTIVE = "Find a dentist and book an appointment"


def set_goals(settings: SettingsFile, on: bool) -> None:
    settings.save({"goals_enabled": on})


@pytest.fixture
def model() -> HeldReplyApi:
    return HeldReplyApi()


@pytest.fixture
def start(start_server, settings, profiles, model):
    profiles.save(AgentProfile(id="test", name="Test", provider="fake", model="test-model"))
    settings.save({"default_agent": "test", "goals_enabled": True})

    async def start_app(**dependencies):
        model_client = provider_client(model)
        return await start_server(providers=StubProviders(client_for=lambda _name: model_client), **dependencies)

    yield start_app
    model.release.set()


def on_disk(conversation_files) -> GoalStore:
    """A store that reads the goals saved on disk right now."""
    return GoalStore(conversation_files.root)


def due(store: GoalStore) -> list:
    now = datetime.now(timezone.utc)
    return [goal for goal in store.wakes() if datetime.fromisoformat(goal.next.at) <= now]


def saved_assignment(conversation_files, store=None, objective=OBJECTIVE, conversation_id="chat-1"):
    """Save a goal before the app starts, the way assigning one saves it."""
    conversation_files.ensure_conversation(conversation_id, title=objective, profile_id="test")
    store = store or on_disk(conversation_files)
    return store, store.create(conversation_id, objective)


async def assign(client, **fields):
    return await client.post(BASE, json={"objective": OBJECTIVE, **fields})


async def chat_turn(client, model):
    """Start a chat turn in chat-1 whose model reply waits until the test releases it."""
    model.hold()
    response = await client.post("/api/chat", json={
        "conversation_id": "chat-1", "profile_id": "test", "message": "How is it going?",
    })
    assert response.status == 200
    await model.received.wait()
    return response


def stream_events(text: str) -> list[dict]:
    return [json.loads(line)["payload"] for line in text.splitlines()]


async def run_status(response) -> str:
    (completed_event,) = [event for event in stream_events(await response.text()) if event["type"] == "agent_completed"]
    return completed_event["status"]


def assert_paused(store: GoalStore) -> None:
    assert store.current("chat-1").paused
    assert due(store) == []


async def test_assign_to_empty_chat_persists_chat_and_initial_wake(start, conversation_files):
    client = await start()
    response = await assign(client)
    assert response.status == 201
    goal = (await response.json())["goal"]
    assert goal["conversation_id"] == "chat-1"
    assert "kind" not in goal and "status" not in goal
    assert goal["next"]["kind"] == "wake" and goal["next"]["reason"] == "planned"
    assert goal["paused"] is False and goal["claim"] is None
    assert "running" not in goal and "profile_id" not in goal
    assert due(on_disk(conversation_files))[0].id == goal["id"]
    assert conversation_files.conversation_exists("chat-1")
    assert conversation_files.list_conversations()[0].title == OBJECTIVE


async def test_only_one_unfinished_goal_and_ended_history_survives(start, conversation_files):
    setup, old = saved_assignment(conversation_files)
    completed(setup, old, "Appointment confirmed for Tuesday")
    client = await start()
    assert (await assign(client, objective="Plan household meals")).status == 201
    assert (await assign(client)).status == 409
    body = await (await client.get(BASE)).json()
    assert body["goal"]["objective"] == "Plan household meals"
    assert "running" not in body
    assert len(body["earlier_goals"]) == 1
    assert body["earlier_goals"][0]["next"] == {"kind": "done", "outcome": "Appointment confirmed for Tuesday"}


async def test_user_plan_edit_conflicts_instead_of_losing_agent_progress(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    setup.update(goal.id, goal.revision, summary="Found three candidates")
    client = await start()
    response = await client.patch(BASE, json={
        "expected_revision": goal.revision,
        "plan": [{"id": "call", "title": "Contact candidates"}],
    })
    assert response.status == 409
    latest = on_disk(conversation_files).current("chat-1")
    assert latest.summary == "Found three candidates"
    response = await client.patch(BASE, json={
        "expected_revision": latest.revision,
        "plan": [{"id": "call", "title": "Contact candidates"}],
    })
    assert response.status == 200
    assert on_disk(conversation_files).current("chat-1").plan[0].id == "call"


async def test_user_plan_edit_keeps_step_progress_as_the_agent_saved_it(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = with_plan(setup, goal, GoalStep(id="find", title="Find three dentists", status="done"))
    client = await start()
    response = await client.patch(BASE, json={
        "expected_revision": goal.revision,
        "plan": [{"id": "find", "title": "Find three dentists near work", "status": "pending"},
                 {"id": "call", "title": "Call them", "status": "done"}],
    })
    assert response.status == 200
    plan = on_disk(conversation_files).current("chat-1").plan
    assert [(step.title, step.status) for step in plan] == [
        ("Find three dentists near work", "done"), ("Call them", "pending"),
    ]


async def test_route_edit_records_user_actor(start, conversation_files):
    client = await start()
    goal = (await (await assign(client)).json())["goal"]
    response = await client.patch(BASE, json={"expected_revision": goal["revision"], "objective": "Find a dentist"})
    assert response.status == 200
    entry = on_disk(conversation_files).read_history(goal["id"])["entries"][0]
    assert entry["summary"] == "Changed the objective."
    assert entry["actor"] == "user" and entry["claim_id"] is None


async def test_patch_requires_same_origin_header(start):
    client = await start()
    goal = (await (await assign(client)).json())["goal"]
    response = await client.patch(BASE, headers={"X-Requested-With": ""}, json={
        "expected_revision": goal["revision"], "objective": "Changed",
    })
    assert response.status == 403


async def test_pause_stops_the_active_run_and_resume_keeps_the_wake(start, model, conversation_files):
    client = await start()
    await assign(client)
    turn = await chat_turn(client, model)
    response = await client.post(BASE + "/pause", json={})
    assert response.status == 200
    assert_paused(on_disk(conversation_files))
    model.release.set()
    assert await run_status(turn) == "stopped"
    response = await client.post(BASE + "/resume", json={})
    assert response.status == 200
    assert (await response.json())["goal"]["paused"] is False
    assert len(due(on_disk(conversation_files))) == 1


async def test_pause_during_wake_run_marks_the_wake_interrupted(start, model, settings, config, conversation_files):
    settings.save({"setup_complete": True})
    model.hold()
    client = await start(config=config.model_copy(update={
        "scheduling": config.scheduling.model_copy(update={"poll_interval": 0.05}),
    }))
    await assign(client)
    await model.received.wait()
    goal = on_disk(conversation_files).current("chat-1")
    assert goal.claim is not None and goal.claim.wake_id == goal.next.id
    assert (await client.post(BASE + "/pause", json={})).status == 200
    current = on_disk(conversation_files).current("chat-1")
    assert current.claim is None
    assert current.next.id == goal.next.id and current.next.reason == "interrupted"


async def test_archive_pauses_and_restore_does_not_restart_goal(start, conversation_files):
    client = await start()
    await assign(client)
    assert (await client.post("/api/conversations/sessions/chat-1/archive")).status == 204
    saved = on_disk(conversation_files)
    assert saved.current("chat-1") is None and due(saved) == []
    assert (await assign(client)).status == 400
    assert (await client.post("/api/conversations/sessions/chat-1/unarchive")).status == 204
    assert_paused(on_disk(conversation_files))


async def test_delete_removes_goal_and_wake(start, conversation_files):
    client = await start()
    await assign(client)
    assert (await client.delete("/api/conversations/sessions/chat-1")).status == 204
    saved = on_disk(conversation_files)
    assert saved.latest_goals() == []
    assert due(saved) == []


async def test_goals_api_is_unavailable_when_experiment_disabled(start, settings, conversation_files):
    client = await start()
    set_goals(settings, False)
    for method, path in [("get", BASE), ("post", BASE), ("patch", BASE), ("post", BASE + "/run"),
                         ("post", BASE + "/pause"), ("post", BASE + "/reopen"), ("post", BASE + "/answers"),
                         ("get", BASE + "/history")]:
        response = await getattr(client, method)(path, json={"objective": "A goal"})
        assert response.status == 403
        assert await response.json() == {"error": "Goals are turned off."}
    assert on_disk(conversation_files).latest_goals() == []


async def test_invalid_assignment_does_not_create_conversation_or_wake(start, conversation_files):
    client = await start()
    response = await assign(client, objective="   ")
    assert response.status == 400
    assert not conversation_files.conversation_exists("chat-1")
    assert on_disk(conversation_files).latest_goals() == []


async def test_edit_and_pause_on_a_goal_whose_file_is_gone_return_404(start, conversation_files):
    client = await start()
    goal = (await (await assign(client)).json())["goal"]
    shutil.rmtree(conversation_files.root / "chat-1" / "goals" / goal["id"])
    response = await client.patch(BASE, json={"expected_revision": goal["revision"], "objective": "Changed"})
    assert response.status == 404
    assert (await client.post(BASE + "/pause", json={})).status == 404


async def test_a_body_with_a_bad_field_returns_400_with_one_sentence(start):
    client = await start()
    response = await client.post(BASE, json={"objective": "Find a dentist", "deadline": "Friday"})
    assert response.status == 400
    assert (await response.json()) == {"error": "Extra inputs are not permitted"}


async def test_edit_while_a_run_holds_the_goal_returns_409_with_the_sentence(start, model, conversation_files):
    client = await start()
    await assign(client)
    await chat_turn(client, model)
    goal = on_disk(conversation_files).current("chat-1")
    assert goal.claim is not None
    response = await client.patch(BASE, json={"expected_revision": goal.revision, "objective": "Changed"})
    assert response.status == 409
    assert (await response.json())["error"] == (
        "The agent is working on this goal. Pause it to edit now, or wait for it to finish."
    )


async def test_archive_pauses_the_goal_before_the_folder_moves(start, conversation_files):
    client = await start()
    await assign(client)
    assert (await client.post("/api/conversations/sessions/chat-1/archive")).status == 204
    assert not (conversation_files.root / "chat-1").exists()
    assert due(on_disk(conversation_files)) == []
    assert (await client.post("/api/conversations/sessions/chat-1/unarchive")).status == 204
    assert_paused(on_disk(conversation_files))


async def test_delete_writes_no_goal_file_after_the_folder_is_removed(start, conversation_files):
    client = await start()
    await assign(client)
    assert (await client.delete("/api/conversations/sessions/chat-1")).status == 204
    assert not (conversation_files.root / "chat-1").exists()
    saved = on_disk(conversation_files)
    assert saved.current("chat-1") is None and saved.latest_goals() == []
    assert (await (await client.get(BASE)).json())["goal"] is None
    stream = await ActivityStream.open(client)
    try:
        message = await stream.next()
        while message["type"] != "goal_snapshot":
            message = await stream.next()
        assert message["goals"] == []
    finally:
        stream.close()


async def test_pause_by_goal_identity_wins_over_new_progress(start, conversation_files):
    setup, seen_goal = saved_assignment(conversation_files)
    setup.update(seen_goal.id, seen_goal.revision, summary="More progress since the UI refreshed")
    client = await start()
    response = await client.post(BASE + "/pause", json={"goal_id": seen_goal.id})
    assert response.status == 200
    assert_paused(on_disk(conversation_files))


async def test_old_control_cannot_pause_a_replacement_goal(start, conversation_files):
    setup, old = saved_assignment(conversation_files)
    old = completed(setup, old)
    saved_assignment(conversation_files, setup, objective="Organize household tasks")
    client = await start()
    response = await client.post(BASE + "/pause", json={"goal_id": old.id})
    assert response.status == 409
    assert on_disk(conversation_files).current("chat-1").paused is False


async def test_control_with_an_expected_revision_is_refused_as_unknown(start, conversation_files):
    client = await start()
    goal = (await (await assign(client)).json())["goal"]
    response = await client.post(BASE + "/pause", json={"expected_revision": goal["revision"]})
    assert response.status == 400
    assert on_disk(conversation_files).current("chat-1").paused is False


def only_these_agents(profiles: AgentProfileStore, *ids):
    profiles.delete("test")
    for agent_id in ids:
        profiles.save(AgentProfile(id=agent_id, name=agent_id, provider="fake", model="fake"))


async def assigned_and_paused(client) -> dict:
    await assign(client)
    response = await client.post(BASE + "/pause", json={})
    assert response.status == 200
    return (await response.json())["goal"]


async def test_resume_after_the_chat_agent_was_deleted_waits_for_another_agent(start, profiles, conversation_files):
    client = await start()
    goal = await assigned_and_paused(client)
    only_these_agents(profiles, "other")
    refused = await client.post(BASE + "/resume", json={"goal_id": goal["id"], "profile_id": "test"})
    assert refused.status == 400
    assert (await refused.json())["error"] == "This chat's agent was deleted or turned off. Choose another agent in the chat."
    assert on_disk(conversation_files).get(goal["id"]).paused is True
    response = await client.post(BASE + "/resume", json={"goal_id": goal["id"], "profile_id": "other"})
    assert response.status == 200
    assert (await response.json())["goal"]["paused"] is False
    assert conversation_files.load_conversation_profile("chat-1") == "other"


async def test_resume_without_a_picked_agent_checks_the_chat_saved_agent(start, profiles, conversation_files):
    client = await start()
    goal = await assigned_and_paused(client)
    conversation_files.save_conversation_profile("chat-1", "deleted")
    only_these_agents(profiles, "test")
    assert (await client.post(BASE + "/resume", json={})).status == 400
    assert on_disk(conversation_files).get(goal["id"]).paused is True


async def test_retry_with_a_new_agent_saves_it_for_the_next_wake(start, profiles, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = failed(setup, goal)
    client = await start()
    only_these_agents(profiles, "other")
    response = await client.post(BASE + "/run", json={"goal_id": goal.id, "profile_id": "other"})
    assert response.status == 200
    assert (await response.json())["goal"]["next"]["reason"] == "retry"
    assert conversation_files.load_conversation_profile("chat-1") == "other"


async def test_refused_run_does_not_change_the_chat_agent(start, profiles, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    setup.pause(scheduled(setup, goal).id)
    client = await start()
    only_these_agents(profiles, "test", "other")
    assert (await client.post(BASE + "/run", json={"profile_id": "other"})).status == 409
    assert conversation_files.load_conversation_profile("chat-1") == "test"


async def test_run_moves_future_wake_to_now(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = scheduled(setup, goal)
    client = await start()
    response = await client.post(BASE + "/run", json={})
    assert response.status == 200
    saved = (await response.json())["goal"]["next"]
    assert saved["id"] == goal.next.id and saved["reason"] == "run_now"
    assert [item.id for item in due(on_disk(conversation_files))] == [goal.id]


async def test_run_from_error_sets_retry_wake(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = failed(setup, goal)
    client = await start()
    response = await client.post(BASE + "/run", json={})
    assert response.status == 200
    saved = (await response.json())["goal"]["next"]
    assert saved["kind"] == "wake" and saved["reason"] == "retry"
    assert [item.id for item in due(on_disk(conversation_files))] == [goal.id]


async def test_run_refused_while_paused(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = scheduled(setup, goal)
    setup.pause(goal.id)
    client = await start()
    response = await client.post(BASE + "/run", json={})
    assert response.status == 409
    assert on_disk(conversation_files).get(goal.id).next == goal.next


async def test_run_refused_while_running(start, model, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = scheduled(setup, goal)
    client = await start()
    await chat_turn(client, model)
    assert (await client.post(BASE + "/run", json={})).status == 409
    assert on_disk(conversation_files).get(goal.id).next == goal.next


async def test_run_refused_while_a_run_holds_the_goal(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = scheduled(setup, goal)
    setup.claim_for_turn(goal.id, "turn")
    client = await start()
    assert (await client.post(BASE + "/run", json={})).status == 409
    assert on_disk(conversation_files).get(goal.id).next == goal.next


async def test_run_refused_on_an_ended_goal(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    done = completed(setup, goal)
    client = await start()
    response = await client.post(BASE + "/run", json={})
    assert on_disk(conversation_files).get(done.id) == done
    assert response.status == 409


async def test_reopen_starts_a_run_with_the_text_and_keeps_plan_and_history(start, model, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    goal = with_plan(setup, goal)
    done = completed(setup, goal)
    client = await start()
    response = await client.post(BASE + "/reopen", json={"goal_id": goal.id, "text": "  Also book a cleaning.  "})
    assert response.status == 200
    body = (await response.json())["goal"]
    assert body["next"] == {"kind": "wait", "question_ids": []}
    assert body["plan"] == [step.model_dump(mode="json") for step in done.plan]
    assert body["history_count"] == done.history_count + 1
    await model.received.wait()
    (request,) = model.requests
    assert request["model"] == "test-model"
    assert model.user_messages()[-1] == "Also book a cleaning."
    assert not any("A goal run started" in str(message.get("content")) for message in request["messages"])
    assert due(on_disk(conversation_files)) == []


async def test_reopen_with_an_unavailable_profile_keeps_the_goal_ended(start, model, profiles, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    done = completed(setup, goal)
    profiles.delete("test")
    client = await start()
    response = await client.post(BASE + "/reopen", json={"text": "Also book a cleaning."})
    assert response.status == 400
    assert (await response.json())["error"] == "Agent profile 'test' not found"
    assert on_disk(conversation_files).get(done.id) == done
    assert model.requests == []


async def test_reopen_refused_while_running(start, model, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    done = completed(setup, goal)
    client = await start()
    await chat_turn(client, model)
    response = await client.post(BASE + "/reopen", json={"text": "Also book a cleaning."})
    assert response.status == 409
    assert on_disk(conversation_files).get(done.id) == done
    assert len(model.requests) == 1


async def test_reopen_refused_when_not_ended(start, model, conversation_files):
    _setup, goal = saved_assignment(conversation_files)
    client = await start()
    response = await client.post(BASE + "/reopen", json={"text": "Also book a cleaning."})
    assert response.status == 409
    assert on_disk(conversation_files).get(goal.id) == goal
    assert model.requests == []


async def test_reopen_refused_for_an_older_goal(start, conversation_files):
    setup, old = saved_assignment(conversation_files)
    old = completed(setup, old)
    _setup, newer = saved_assignment(conversation_files, setup, objective="Plan household meals")
    newer = completed(setup, newer)
    client = await start()
    response = await client.post(BASE + "/reopen", json={"goal_id": old.id, "text": "Try again."})
    assert response.status == 409
    saved = on_disk(conversation_files)
    assert saved.get(old.id) == old and saved.get(newer.id) == newer


async def test_reopen_needs_text(start, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    done = completed(setup, goal)
    client = await start()
    assert (await client.post(BASE + "/reopen", json={"text": "   "})).status == 400
    assert on_disk(conversation_files).get(done.id) == done


@pytest.mark.parametrize("operation", ["assign", "resume"])
async def test_disable_wins_over_goal_mutation_waiting_for_body(start, monkeypatch, operation, conversation_files):
    client = await start()
    if operation == "resume":
        await assigned_and_paused(client)
    path = BASE if operation == "assign" else BASE + "/resume"
    entered = asyncio.Event()
    release = asyncio.Event()
    original_text = web.Request.text

    async def delayed_text(request):
        if request.path == path:
            entered.set()
            await release.wait()
        return await original_text(request)

    monkeypatch.setattr(web.Request, "text", delayed_text)

    async def request_mutation():
        body = {"objective": "Plan the household schedule"} if operation == "assign" else {}
        return await client.post(path, json=body)

    pending = asyncio.create_task(request_mutation())
    try:
        await asyncio.wait_for(entered.wait(), timeout=1)
        disabled = await client.put("/api/settings", json={"goals_enabled": False})
        assert disabled.status == 200
        release.set()
        response = await asyncio.wait_for(pending, timeout=1)
        assert response.status == 403
        saved = on_disk(conversation_files)
        assert due(saved) == []
        if operation == "assign":
            assert saved.latest_goals() == []
            assert not conversation_files.conversation_exists("chat-1")
        else:
            assert saved.current("chat-1").paused
        assert (await client.put("/api/settings", json={"goals_enabled": True})).status == 200
        assert due(on_disk(conversation_files)) == []
    finally:
        release.set()
        await pending


async def test_history_is_lazy_searchable_paged_and_scoped_to_its_conversation(start, settings, conversation_files):
    setup, goal = saved_assignment(conversation_files)
    for index in range(60):
        goal = setup.update(goal.id, goal.revision, summary=f"Progress {index}")
    _setup, other = saved_assignment(conversation_files, setup, objective="Private goal", conversation_id="other-chat")
    client = await start()
    snapshot = await (await client.get(BASE)).json()
    assert snapshot["goal"]["summary"] == "Progress 59"
    assert snapshot["earlier_goals"] == []
    url = BASE + "/history"
    first = await (await client.get(url, params={"goal_id": goal.id, "q": "Progress"})).json()
    second = await (await client.get(url, params={"goal_id": goal.id, "q": "Progress", "before": first["next_before"]})).json()
    assert len(first["entries"]) == len(second["entries"]) == 20
    assert not {e["id"] for e in first["entries"]} & {e["id"] for e in second["entries"]}
    assert {e["actor"] for e in first["entries"]} == {"user"}
    match = await (await client.get(url, params={"goal_id": goal.id, "q": "Progress 0"})).json()
    assert match["entries"][0]["data"]["summary"] == "Progress 0"
    other_url = "/api/conversations/sessions/other-chat/goal/history"
    assert (await client.get(other_url, params={"goal_id": other.id})).status == 200
    assert (await client.get(url, params={"goal_id": other.id})).status == 404
    assert (await client.get(url, params={"goal_id": goal.id, "before": "-1"})).status == 400
    set_goals(settings, False)
    assert (await client.get(url, params={"goal_id": goal.id})).status == 403


@pytest.mark.parametrize("field,value", [
    ("constraints", "Mornings only"), ("success_criteria", ["Booked"]), ("kind", "ongoing"),
    ("status", "completed"), ("next", {"kind": "done", "outcome": "Forged"}), ("summary", "Forged"),
])
async def test_removed_or_agent_only_fields_are_rejected_by_assignment_and_edit(start, field, value, conversation_files):
    client = await start()
    response = await assign(client, **{field: value})
    assert response.status == 400
    assert not on_disk(conversation_files).latest_goals()
    goal = (await (await assign(client)).json())["goal"]
    response = await client.patch(BASE, json={"expected_revision": goal["revision"], field: value})
    assert response.status == 400
    assert on_disk(conversation_files).current("chat-1").revision == goal["revision"]


async def test_answers_with_no_profile_use_the_chat_saved_profile(start, model, profiles, conversation_files):
    profiles.save(AgentProfile(id="helper", name="Helper", provider="fake", model="helper-model"))
    setup, goal = saved_assignment(conversation_files)
    conversation_files.save_conversation_profile("chat-1", "helper")
    goal = setup.claim_for_turn(goal.id, "turn")
    goal = ask(setup, goal, "turn", "day", "Which day works?")
    choose(setup, goal, "turn", action="wait_for_input", question_ids=["day"])
    setup.finish_run(goal.id, "turn", "run-0", "success")
    client = await start()
    response = await client.post(BASE + "/answers", json={"goal_id": goal.id, "answers": [
        {"question_id": "day", "question_revision": 1, "answer": "Saturday"},
    ]})
    assert response.status == 200
    events = stream_events(await response.text())
    assert [event["content"] for event in events if event["type"] == "user_message"] == ["Saturday"]
    (request,) = model.requests
    assert request["model"] == "helper-model"
    assert model.user_messages()[-1].startswith("[Answers to your goal questions]")


async def test_answers_refused_when_goals_turn_off_during_the_body_read(start, model, monkeypatch, settings):
    client = await start()
    goal = (await (await assign(client)).json())["goal"]
    original_text = web.Request.text

    async def turn_off_while_reading(request):
        text = await original_text(request)
        set_goals(settings, False)
        return text

    monkeypatch.setattr(web.Request, "text", turn_off_while_reading)
    response = await client.post(BASE + "/answers", json={"goal_id": goal["id"], "answers": [
        {"question_id": "day", "question_revision": 1, "answer": "Saturday"},
    ]})
    assert response.status == 403
    assert model.requests == []
