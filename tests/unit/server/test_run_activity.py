"""The activity stream follows runs the runtime owns without retaining past completions."""

import asyncio
from pathlib import Path

import pytest

from agent_core import ExecutionResult
from agent_runtime import AgentRunRequest, AgentRuntime, RunSession
from tests.no_browser import NoBrowser
from tests.fake_profiles import any_profile
from conversations import ConversationStore
from goals import GoalStore

from tests.unit.server.support import ActivityStream

pytestmark = pytest.mark.unit

CHATS = ("conversation_resync",)


class Runner:
    def __init__(self) -> None:
        self.sessions: dict[str, RunSession] = {}
        self.release: dict[str, asyncio.Event] = {}

    async def run(self, request: AgentRunRequest, session: RunSession) -> ExecutionResult:
        self.sessions[request.conversation_id] = session
        release = self.release.setdefault(request.conversation_id, asyncio.Event())
        await release.wait()
        return ExecutionResult(request.message)


def request(cid: str, outcome: str = 'success') -> AgentRunRequest:
    return AgentRunRequest(cid, outcome, None, None)


@pytest.fixture
def runner():
    return Runner()


@pytest.fixture
async def runtime(runner, conversation_files, artifacts):
    runtime = AgentRuntime(
        runner, resolve_profile=any_profile, conversations=ConversationStore(conversation_files), artifacts=artifacts,
        browser_runtime=NoBrowser(),
    )
    yield runtime
    await runtime.close()


async def _stream(client) -> ActivityStream:
    return await ActivityStream.open(client)


async def test_activity_snapshot_starts_and_results_cover_independent_runs(start_server, runner, runtime) -> None:
    client = await start_server(agent_runtime=runtime)
    first = await runtime.start(request('one'))
    stream = await _stream(client)
    assert await stream.next(skip=CHATS) == {'type': 'run_snapshot', 'runs': [
        {'conversation_id': 'one', 'run_id': first.run_id},
    ]}
    second = await runtime.start(request('two', 'error'))
    assert await stream.next(skip=CHATS) == {'type': 'run_started', 'runs': [
        {'conversation_id': 'two', 'run_id': second.run_id},
    ]}
    runner.release['two'].set()
    assert await stream.next(skip=CHATS) == {'type': 'run_finished', 'runs': [
        {'conversation_id': 'two', 'run_id': second.run_id},
    ]}
    assert (await second.wait()).status == 'error'
    assert runtime.active_for_conversation('one') is not None
    runner.release['one'].set()
    assert (await stream.next(skip=CHATS))['runs'][0]['run_id'] == first.run_id


async def test_activity_disconnect_does_not_stop_runs_and_reconnect_has_no_history(start_server, runner, runtime) -> None:
    client = await start_server(agent_runtime=runtime)
    stream = await _stream(client)
    assert await stream.next(skip=CHATS) == {'type': 'run_snapshot', 'runs': []}
    first = await runtime.start(request('one'))
    await stream.next(skip=CHATS)
    stream.close()
    await asyncio.sleep(0.05)
    assert runtime.active_for_conversation('one') is not None
    assert not runner.sessions['one'].stop_event.is_set()
    reconnect = await _stream(client)
    assert (await reconnect.next(skip=CHATS))['runs'][0]['run_id'] == first.run_id
    runner.release['one'].set()
    await first.wait()
    reconnect.close()
    fresh = await _stream(client)
    assert await fresh.next(skip=CHATS) == {'type': 'run_snapshot', 'runs': []}


async def test_activity_reports_stop_before_first_agent_event(start_server, runtime) -> None:
    client = await start_server(agent_runtime=runtime)
    stream = await _stream(client)
    await stream.next(skip=CHATS)
    handle = await runtime.start(request('one'))
    handle.stop()
    assert (await stream.next(skip=CHATS))['type'] == 'run_started'
    assert (await stream.next(skip=CHATS))['type'] == 'run_finished'
    assert (await handle.wait()).status == 'stopped'


async def test_run_observation_failure_cannot_fail_start_and_unsubscribes(runtime) -> None:
    seen = []

    def broken(handle):
        seen.append(handle.conversation_id)
        raise ValueError('observer failure')

    with runtime.observe_runs(broken) as active:
        assert active == ()
        handle = await runtime.start(request('one'))
    second = await runtime.start(request('two'))
    assert seen == ['one']
    handle.stop()
    second.stop()
    await handle.wait()
    await second.wait()


@pytest.fixture
def goals(tmp_path, settings):
    settings.save({'goals_enabled': True})
    return GoalStore(tmp_path / 'conversations')


async def test_first_messages_are_run_snapshot_then_goal_snapshot(start_server, runtime, goals) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    stream = await _stream(await start_server(agent_runtime=runtime, goal_store=goals))
    assert (await stream.next(skip=CHATS))['type'] == 'run_snapshot'
    snapshot = await stream.next(skip=CHATS)
    assert snapshot['type'] == 'goal_snapshot'
    assert [item['id'] for item in snapshot['goals']] == [goal.id]


async def test_goal_saves_send_goal_changed_with_the_whole_goal(start_server, runtime, goals) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    stream = await _stream(await start_server(agent_runtime=runtime, goal_store=goals))
    await stream.next(skip=CHATS)
    await stream.next(skip=CHATS)
    goals.update(goal.id, goal.revision, summary='Booked the pavilion.')
    changed = await stream.next(skip=CHATS)
    assert changed['type'] == 'goal_changed' and changed['conversation_id'] == 'chat'
    assert changed['goal']['summary'] == 'Booked the pavilion.' and changed['goal']['plan'] == []
    goals.claim_for_turn(goal.id, 'turn')
    goals.bind_run(goal.id, 'turn', 'run-7')
    claimed = await stream.next(skip=CHATS)
    bound = await stream.next(skip=CHATS)
    assert claimed['goal']['claim'] == {'id': 'turn', 'wake_id': None}
    assert bound['goal']['last_run_id'] == 'run-7'


async def test_nothing_goal_related_is_sent_while_goals_are_off(start_server, runtime, goals, settings) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    settings.save({'goals_enabled': False})
    stream = await _stream(await start_server(agent_runtime=runtime, goal_store=goals))
    assert (await stream.next(skip=CHATS))['type'] == 'run_snapshot'
    goals.update(goal.id, goal.revision, summary='Hidden.')
    started = await runtime.start(request('one'))
    assert (await stream.next(skip=CHATS))['type'] == 'run_started'
    started.stop()


async def test_turning_goals_on_sends_open_streams_the_goals(start_server, runtime, goals, settings) -> None:
    goal = goals.create('chat', 'Plan the reunion')
    settings.save({'goals_enabled': False})
    client = await start_server(agent_runtime=runtime, goal_store=goals)
    stream = await _stream(client)
    assert (await stream.next(skip=CHATS))['type'] == 'run_snapshot'
    assert (await client.put('/api/settings', json={'goals_enabled': True})).status == 200
    snapshot = await stream.next(skip=CHATS)
    assert snapshot['type'] == 'goal_snapshot'
    assert [item['id'] for item in snapshot['goals']] == [goal.id]


async def test_goal_snapshot_reads_no_goal_files(start_server, runtime, goals, monkeypatch) -> None:
    goals.create('chat', 'Plan the reunion')
    goals.load()
    client = await start_server(agent_runtime=runtime, goal_store=goals)
    original = Path.read_text

    def refuse(path, *args, **kwargs):
        if 'goals' in path.parts:
            raise AssertionError('The snapshot must not read goal files')
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', refuse)
    stream = await _stream(client)
    await stream.next(skip=CHATS)
    assert len((await stream.next(skip=CHATS))['goals']) == 1
