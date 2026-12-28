"""The activity stream follows runs the runtime owns without retaining past completions."""

import asyncio
from pathlib import Path

import pytest

from goals import GoalStore

from tests.unit.server.conversation_providers import (
    completion, next_record, remaining_records, send_chat, use_test_agent,
)
from tests.unit.server.held_chats import HeldChats
from tests.unit.server.support import ActivityStream

pytestmark = pytest.mark.unit

CHATS = ('conversation_resync', 'conversation_changed', 'conversation_removed')
RUNS = ('run_started', 'run_finished')


@pytest.fixture
def model():
    return HeldChats()


@pytest.fixture
def start_app(start_server, settings, profiles, model):
    """Start the app with the test agent. Goals saved before this call are loaded."""
    use_test_agent(settings, profiles)

    async def start():
        return await start_server(model=model)

    yield start
    model.release_all()


@pytest.fixture
async def client(start_app):
    return await start_app()


async def _stream(client) -> ActivityStream:
    return await ActivityStream.open(client)


async def _active_run(client, conversation_id: str) -> dict | None:
    response = await client.post(f'/api/conversations/sessions/{conversation_id}/resume')
    assert response.status == 200
    return (await response.json())['active_run']


async def test_activity_snapshot_starts_and_results_cover_independent_runs(client, model) -> None:
    one = await send_chat(client, 'one')
    first = await next_record(one)
    await model.waiting('hello')
    stream = await _stream(client)
    assert await stream.next(skip=CHATS) == {'type': 'run_snapshot', 'runs': [
        {'conversation_id': 'one', 'run_id': first['run_id']},
    ]}
    two = await send_chat(client, 'two', '<<FAIL>>broken<<END>>')
    second = await next_record(two)
    assert await stream.next(skip=CHATS) == {'type': 'run_started', 'runs': [
        {'conversation_id': 'two', 'run_id': second['run_id']},
    ]}
    model.release('<<FAIL>>broken<<END>>')
    assert await stream.next(skip=CHATS) == {'type': 'run_finished', 'runs': [
        {'conversation_id': 'two', 'run_id': second['run_id']},
    ]}
    assert completion(await remaining_records(two)) == 'error'
    assert (await _active_run(client, 'one'))['run_id'] == first['run_id']
    model.release('hello')
    assert (await stream.next(skip=CHATS))['runs'][0]['run_id'] == first['run_id']


async def test_activity_disconnect_does_not_stop_runs_and_reconnect_has_no_history(client, model) -> None:
    stream = await _stream(client)
    assert await stream.next(skip=CHATS) == {'type': 'run_snapshot', 'runs': []}
    one = await send_chat(client, 'one')
    first = await next_record(one)
    await model.waiting('hello')
    await stream.next(skip=CHATS)
    stream.close()
    await asyncio.sleep(0.05)
    assert (await _active_run(client, 'one'))['run_id'] == first['run_id']
    reconnect = await _stream(client)
    assert (await reconnect.next(skip=CHATS))['runs'][0]['run_id'] == first['run_id']
    model.release('hello')
    assert completion(await remaining_records(one)) == 'success'
    reconnect.close()
    fresh = await _stream(client)
    assert await fresh.next(skip=CHATS) == {'type': 'run_snapshot', 'runs': []}


async def test_activity_reports_a_run_stopped_while_the_model_answers(client, model) -> None:
    stream = await _stream(client)
    await stream.next(skip=CHATS)
    run = await send_chat(client, 'one')
    assert (await stream.next(skip=CHATS))['type'] == 'run_started'
    await model.waiting('hello')
    assert (await client.post('/api/chat/stop?conversation_id=one')).status == 200
    model.release('hello')
    assert (await stream.next(skip=CHATS))['type'] == 'run_finished'
    assert completion(await remaining_records(run)) == 'stopped'


@pytest.fixture
def goals(settings, conversation_files):
    settings.save({'goals_enabled': True})
    return GoalStore(conversation_files.root)


async def test_first_messages_are_run_snapshot_then_goal_snapshot(start_app, goals) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    stream = await _stream(await start_app())
    assert (await stream.next(skip=CHATS))['type'] == 'run_snapshot'
    snapshot = await stream.next(skip=CHATS)
    assert snapshot['type'] == 'goal_snapshot'
    assert [item['id'] for item in snapshot['goals']] == [goal.id]


async def test_goal_saves_send_goal_changed_with_the_whole_goal(start_app, goals) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    client = await start_app()
    stream = await _stream(client)
    await stream.next(skip=CHATS)
    await stream.next(skip=CHATS)
    edit = await client.patch('/api/conversations/sessions/chat/goal', json={
        'expected_revision': goal.revision, 'plan': [{'id': 'book', 'title': 'Book the pavilion'}],
    })
    assert edit.status == 200
    changed = await stream.next(skip=CHATS)
    assert changed['type'] == 'goal_changed' and changed['conversation_id'] == 'chat'
    assert changed['goal']['objective'] == 'Plan the reunion'
    assert [step['title'] for step in changed['goal']['plan']] == ['Book the pavilion']
    run_id = (await next_record(await send_chat(client, 'chat')))['run_id']
    claimed = await stream.next(skip=CHATS + RUNS)
    bound = await stream.next(skip=CHATS + RUNS)
    assert claimed['goal']['claim'] == {'id': run_id, 'wake_id': None}
    assert bound['goal']['last_run_id'] == run_id


async def test_nothing_goal_related_is_sent_while_goals_are_off(start_app, model, goals, settings) -> None:
    goals.create('chat', 'Plan the reunion')
    settings.save({'goals_enabled': False})
    model.release('hello')
    client = await start_app()
    await remaining_records(await send_chat(client, 'chat'))
    stream = await _stream(client)
    assert (await stream.next(skip=CHATS))['type'] == 'run_snapshot'
    assert (await client.post('/api/conversations/sessions/chat/archive')).status == 204
    await send_chat(client, 'one')
    assert (await stream.next(skip=CHATS))['type'] == 'run_started'


async def test_turning_goals_on_sends_open_streams_the_goals(start_app, goals, settings) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    settings.save({'goals_enabled': False})
    client = await start_app()
    stream = await _stream(client)
    assert (await stream.next(skip=CHATS))['type'] == 'run_snapshot'
    assert (await client.put('/api/settings', json={'goals_enabled': True})).status == 200
    snapshot = await stream.next(skip=CHATS)
    assert snapshot['type'] == 'goal_snapshot'
    assert [item['id'] for item in snapshot['goals']] == [goal.id]


async def test_goal_snapshot_reads_no_goal_files(start_app, goals, monkeypatch) -> None:
    goals.create('chat', 'Plan the reunion')
    client = await start_app()
    first = await _stream(client)
    await first.next(skip=CHATS)
    await first.next(skip=CHATS)
    first.close()
    original = Path.read_text

    def refuse(path, *args, **kwargs):
        if 'goals' in path.parts:
            raise AssertionError('The snapshot must not read goal files')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', refuse)
    stream = await _stream(client)
    await stream.next(skip=CHATS)
    assert len((await stream.next(skip=CHATS))['goals']) == 1
