"""Sending while the agent works queues the message; the queue can be edited over HTTP."""

from __future__ import annotations

import asyncio

import pytest

from events import AgentEvent, UserMessagePayload
from agent_core import ExecutionResult
from agent_runtime import AgentRuntime
from tests.no_browser import NoBrowser
from tests.fake_profiles import any_profile
from conversations import ConversationStore
from goals import GoalRunExtension, GoalStore

from tests.unit.goals.support import waiting

CHAT = {"conversation_id": "chat-1", "profile_id": "assistant", "message": "start"}
ANSWERS = "/api/conversations/sessions/chat-1/goal/answers"


class WorkingRunner:
    """Publishes the opening message, then works until released."""

    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def run(self, request, session):
        session.events.add_event(AgentEvent(payload=UserMessagePayload(
            type="user_message", content=request.message, context=list(request.context),
        )))
        self.started.set()
        await self.release.wait()
        return ExecutionResult("success")


@pytest.fixture
async def queue_client(tmp_path, start_server, settings, conversation_files, artifacts):
    settings.save({"goals_enabled": True})
    store = GoalStore(tmp_path / "goals")
    runner = WorkingRunner()
    runtime = AgentRuntime(
        runner, resolve_profile=any_profile, conversations=ConversationStore(conversation_files), artifacts=artifacts,
        browser_runtime=NoBrowser(),
        extensions=[GoalRunExtension(store, enabled=settings.goals_enabled)],
    )
    client = await start_server(agent_runtime=runtime, goal_store=store)
    try:
        yield client, runner, runtime, store
    finally:
        runner.release.set()
        await runtime.close()


async def start_run(client, runner):
    response = await client.post("/api/chat", json=CHAT)
    assert response.status == 200
    await runner.started.wait()
    return response


async def test_chat_while_the_agent_works_returns_202_with_the_queued_message(queue_client):
    client, runner, runtime, _ = queue_client
    stream = await start_run(client, runner)
    run_id = runtime.active_for_conversation("chat-1").run_id
    queued = await client.post("/api/chat", json={**CHAT, "message": "also this"})
    assert queued.status == 202
    body = await queued.json()
    assert body["nudge"]["run_id"] == run_id
    assert isinstance(body["nudge"]["id"], str) and body["nudge"]["id"]
    stream.close()


async def test_chat_with_files_while_the_agent_works_returns_409(queue_client):
    client, runner, _, _ = queue_client
    stream = await start_run(client, runner)
    response = await client.post("/api/chat", json={
        **CHAT, "message": "see file", "data": [{"base64": "aGk=", "content_type": "text/plain", "filename": "a.txt"}],
    })
    assert response.status == 409
    assert (await response.json())["error"] == "Files can be sent after the agent finishes."
    stream.close()


async def test_delete_nudge_removes_it_once_then_reports_it_was_read(queue_client):
    client, runner, runtime, _ = queue_client
    assert (await client.delete("/api/chat/nudges/missing?conversation_id=chat-1")).status == 404
    stream = await start_run(client, runner)
    nudge_id = (await (await client.post("/api/chat", json={**CHAT, "message": "oops"})).json())["nudge"]["id"]
    removed = await client.delete(f"/api/chat/nudges/{nudge_id}?conversation_id=chat-1")
    assert removed.status == 200 and await removed.json() == {"ok": True}
    again = await client.delete(f"/api/chat/nudges/{nudge_id}?conversation_id=chat-1")
    assert again.status == 409
    assert (await again.json())["error"] == "The agent already read this message."
    handle = runtime.active_for_conversation("chat-1")
    runner.release.set()
    await handle.wait()
    lines = (await stream.text()).splitlines()
    assert any('"nudge_removed"' in line and '"removed"' in line for line in lines)
    assert any('"nudge_queued"' in line for line in lines)


async def test_goal_answers_route_starts_a_run_and_saves_when_it_opens(queue_client):
    client, runner, _, store = queue_client
    goal = waiting(store, store.create("chat-1", "Find a dentist"), "insurance", "Which insurance plan?")
    body = {"goal_id": goal.id, "answers": [{"question_id": "insurance", "question_revision": 1, "answer": "Aetna"}]}
    response = await client.post(ANSWERS, json=body)
    assert response.status == 200
    await runner.started.wait()
    assert [answer.answer for answer in store.get(goal.id).questions[0].answers] == ["Aetna"]
    runner.release.set()
    text = await response.text()
    assert '"goal_question"' in text
    repeated = await client.post(ANSWERS, json=body)
    assert repeated.status == 409
    assert "already sent" in (await repeated.json())["error"]


async def test_goal_answers_route_queues_while_the_agent_works(queue_client):
    client, runner, _, store = queue_client
    goal = waiting(store, store.create("chat-1", "Find a dentist"), "insurance", "Which insurance plan?")
    stream = await start_run(client, runner)
    response = await client.post(ANSWERS, json={
        "goal_id": goal.id, "answers": [{"question_id": "insurance", "question_revision": 1, "answer": "Aetna"}],
    })
    assert response.status == 202
    assert "nudge" in await response.json()
    assert store.get(goal.id).questions[0].answers == []
    stream.close()


async def test_goal_answers_route_refuses_stale_versions_and_disabled_goals(queue_client, settings):
    client, _, _, store = queue_client
    goal = waiting(store, store.create("chat-1", "Find a dentist"), "insurance", "Which insurance plan?")
    body = {"goal_id": goal.id, "answers": [{"question_id": "insurance", "question_revision": 2, "answer": "Aetna"}]}
    stale = await client.post(ANSWERS, json=body)
    assert stale.status == 409
    settings.save({"goals_enabled": False})
    assert (await client.post(ANSWERS, json=body)).status == 403
