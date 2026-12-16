"""Stop and turning Goals off in settings end a goal chat turn without changing the goal."""

from __future__ import annotations

import json

import pytest

from agents import AgentProfile
from goals import GoalStore

from tests.unit.goals.support import create, scheduled, waiting
from tests.unit.server.held_reply_api import HeldReplyApi
from tests.provider_clients import provider_client
from tests.unit.server.support import StubProviders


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


def goal_in_chat(conversation_files, shape):
    """Save a goal in the chat before the app starts, shaped by one of the goal store helpers."""
    conversation_files.ensure_conversation("chat", title="Plan the family reunion", profile_id="assistant")
    store = GoalStore(conversation_files.root)
    return shape(store, create(store))


def saved_goal(conversation_files, goal_id):
    return GoalStore(conversation_files.root).get(goal_id)


async def start_chat_turn(client, model):
    response = await client.post("/api/chat", json={
        "conversation_id": "chat", "profile_id": "assistant", "message": "How is it going?",
    })
    assert response.status == 200
    await model.received.wait()
    return response


async def run_status(response) -> str:
    events = [json.loads(line) for line in (await response.text()).splitlines()]
    (completed,) = [event["payload"] for event in events if event["payload"]["type"] == "agent_completed"]
    return completed["status"]


async def test_stop_does_not_pause_goal(start, model, conversation_files):
    goal = goal_in_chat(conversation_files, scheduled)
    client = await start()
    turn = await start_chat_turn(client, model)
    assert saved_goal(conversation_files, goal.id).claim is not None
    response = await client.post("/api/chat/stop?conversation_id=chat")
    assert response.status == 200
    model.release.set()
    assert await run_status(turn) == "stopped"
    current = saved_goal(conversation_files, goal.id)
    assert current.paused is False
    assert current.next == goal.next
    assert current.claim is None
    assert current.revision == goal.revision


async def test_turning_goals_off_in_settings_stops_a_goal_chat_turn(start, model, conversation_files):
    goal = goal_in_chat(conversation_files, waiting)
    client = await start()
    turn = await start_chat_turn(client, model)
    assert saved_goal(conversation_files, goal.id).claim is not None
    response = await client.put("/api/settings", json={"goals_enabled": False})
    assert response.status == 200
    model.release.set()
    assert await run_status(turn) == "stopped"
    current = saved_goal(conversation_files, goal.id)
    assert current.claim is None
    assert current.next == goal.next
    assert current.revision == goal.revision
    assert current.paused is False
