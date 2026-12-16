"""Sending while the agent works queues the message; the queue can be edited over HTTP."""

from __future__ import annotations

import pytest

from agents import AgentProfile
from goals import GoalStore

from tests.unit.goals.support import waiting
from tests.unit.server.held_reply_api import HeldReplyApi
from tests.provider_clients import provider_client
from tests.unit.server.support import StubProviders

CHAT = {"conversation_id": "chat-1", "profile_id": "assistant", "message": "start"}
ANSWERS = "/api/conversations/sessions/chat-1/goal/answers"


@pytest.fixture
def model() -> HeldReplyApi:
    return HeldReplyApi(held=True)


@pytest.fixture
def start(start_server, settings, profiles, model):
    profiles.save(AgentProfile(id="assistant", name="Assistant", provider="fake", model="fake-model"))
    settings.save({"default_agent": "assistant", "goals_enabled": True})

    async def start_app():
        model_client = provider_client(model)
        return await start_server(providers=StubProviders(client_for=lambda _name: model_client))

    yield start_app
    model.release.set()


def waiting_goal(conversation_files):
    """A goal in chat-1 that asked which insurance plan to use, saved before the app starts."""
    conversation_files.ensure_conversation("chat-1", title="Find a dentist", profile_id="assistant")
    store = GoalStore(conversation_files.root)
    return waiting(store, store.create("chat-1", "Find a dentist"), "insurance", "Which insurance plan?")


def saved_goal(conversation_files, goal_id):
    return GoalStore(conversation_files.root).get(goal_id)


async def start_run(client, model):
    response = await client.post("/api/chat", json=CHAT)
    assert response.status == 200
    await model.received.wait()
    return response


async def test_chat_while_the_agent_works_returns_202_with_the_queued_message(start, model):
    client = await start()
    stream = await start_run(client, model)
    queued = await client.post("/api/chat", json={**CHAT, "message": "also this"})
    assert queued.status == 202
    body = await queued.json()
    model.release.set()
    lines = (await stream.text()).splitlines()
    assert lines and all(f'"run_id": "{body["nudge"]["run_id"]}"' in line for line in lines)
    assert isinstance(body["nudge"]["id"], str) and body["nudge"]["id"]
    assert "also this" in model.user_messages()


async def test_chat_with_files_while_the_agent_works_returns_409(start, model):
    client = await start()
    stream = await start_run(client, model)
    response = await client.post("/api/chat", json={
        **CHAT, "message": "see file", "data": [{"base64": "aGk=", "content_type": "text/plain", "filename": "a.txt"}],
    })
    assert response.status == 409
    assert (await response.json())["error"] == "Files can be sent after the agent finishes."
    stream.close()


async def test_delete_nudge_removes_it_once_then_reports_it_was_read(start, model):
    client = await start()
    assert (await client.delete("/api/chat/nudges/missing?conversation_id=chat-1")).status == 404
    stream = await start_run(client, model)
    nudge_id = (await (await client.post("/api/chat", json={**CHAT, "message": "oops"})).json())["nudge"]["id"]
    removed = await client.delete(f"/api/chat/nudges/{nudge_id}?conversation_id=chat-1")
    assert removed.status == 200 and await removed.json() == {"ok": True}
    again = await client.delete(f"/api/chat/nudges/{nudge_id}?conversation_id=chat-1")
    assert again.status == 409
    assert (await again.json())["error"] == "The agent already read this message."
    model.release.set()
    lines = (await stream.text()).splitlines()
    assert any('"nudge_removed"' in line and '"removed"' in line for line in lines)
    assert any('"nudge_queued"' in line for line in lines)
    assert "oops" not in model.user_messages()


async def test_goal_answers_route_starts_a_run_and_saves_when_it_opens(start, model, conversation_files):
    goal = waiting_goal(conversation_files)
    client = await start()
    body = {"goal_id": goal.id, "answers": [{"question_id": "insurance", "question_revision": 1, "answer": "Aetna"}]}
    response = await client.post(ANSWERS, json=body)
    assert response.status == 200
    await model.received.wait()
    assert [answer.answer for answer in saved_goal(conversation_files, goal.id).questions[0].answers] == ["Aetna"]
    model.release.set()
    text = await response.text()
    assert '"goal_question"' in text
    repeated = await client.post(ANSWERS, json=body)
    assert repeated.status == 409
    assert "already sent" in (await repeated.json())["error"]


async def test_goal_answers_route_queues_while_the_agent_works(start, model, conversation_files):
    goal = waiting_goal(conversation_files)
    client = await start()
    stream = await start_run(client, model)
    response = await client.post(ANSWERS, json={
        "goal_id": goal.id, "answers": [{"question_id": "insurance", "question_revision": 1, "answer": "Aetna"}],
    })
    assert response.status == 202
    assert "nudge" in await response.json()
    assert saved_goal(conversation_files, goal.id).questions[0].answers == []
    stream.close()


async def test_goal_answers_route_refuses_stale_versions_and_disabled_goals(start, settings, conversation_files):
    goal = waiting_goal(conversation_files)
    client = await start()
    body = {"goal_id": goal.id, "answers": [{"question_id": "insurance", "question_revision": 2, "answer": "Aetna"}]}
    stale = await client.post(ANSWERS, json=body)
    assert stale.status == 409
    settings.save({"goals_enabled": False})
    assert (await client.post(ANSWERS, json=body)).status == 403
