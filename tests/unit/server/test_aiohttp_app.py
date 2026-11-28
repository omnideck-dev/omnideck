"""Input validation at the agent-run API edge, and the browser app's entry files.

The chat and stop endpoints must reject requests without a ``conversation_id``
instead of silently falling back to a shared "default" conversation.
"""

from __future__ import annotations

import asyncio

import pytest

from agent_core import ExecutionResult
from agent_runtime import AgentRunRequest, AgentRuntime
from tests.no_browser import NoBrowser
from tests.fake_profiles import any_profile
from conversations import ConversationStore

pytestmark = pytest.mark.unit


class StoppableRunner:
    """Runs until the run is asked to stop."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()

    async def run(self, request, session) -> ExecutionResult:
        self.entered.set()
        await session.stop_event.wait()
        return ExecutionResult("stopped")


@pytest.mark.parametrize("body", [
    {"message": "hi", "profile_id": "omnideck"},
    {"message": "hi", "profile_id": "omnideck", "conversation_id": None},
    {"message": "hi", "profile_id": "omnideck", "conversation_id": ""},
])
async def test_chat_without_a_conversation_id_returns_400(start_server, body) -> None:
    client = await start_server()
    response = await client.post("/api/chat", json=body)
    assert response.status == 400
    assert (await response.json())["error"] == "conversation_id is required."


async def test_chat_with_a_blank_message_returns_400(start_server) -> None:
    client = await start_server()
    response = await client.post("/api/chat", json={
        "message": "   ", "profile_id": "omnideck", "conversation_id": "abc",
    })
    assert response.status == 400
    assert (await response.json())["error"] == "Message field is required."


@pytest.mark.parametrize("query", ["", "?conversation_id="])
async def test_stop_without_a_conversation_id_returns_400(start_server, query) -> None:
    client = await start_server()
    response = await client.post("/api/chat/stop" + query)
    assert response.status == 400
    assert (await response.json())["error"] == "conversation_id is required."


async def test_stop_ends_the_conversation_run_the_runtime_owns(start_server, conversation_files, artifacts) -> None:
    runner = StoppableRunner()
    runtime = AgentRuntime(
        runner, resolve_profile=any_profile, conversations=ConversationStore(conversation_files), artifacts=artifacts,
        browser_runtime=NoBrowser(),
    )
    client = await start_server(agent_runtime=runtime)
    handle = await runtime.start(AgentRunRequest("conversation-1", "hello", None, None))
    await runner.entered.wait()

    response = await client.post("/api/chat/stop?conversation_id=conversation-1")

    assert response.status == 200
    assert (await asyncio.wait_for(handle.wait(), 2)).status == "stopped"


async def test_run_events_rejects_a_cursor_that_is_not_an_integer(start_server) -> None:
    client = await start_server()
    response = await client.get("/api/chat/runs/run-1/events?after=later")
    assert response.status == 400


async def test_run_events_for_a_finished_or_unknown_run_returns_404(start_server) -> None:
    client = await start_server()
    response = await client.get("/api/chat/runs/run-1/events?after=3")
    assert response.status == 404


@pytest.fixture
def ui_dist(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    return dist


async def test_index_must_revalidate_so_deploys_load_new_hashed_assets(start_server, ui_dist) -> None:
    (ui_dist / "index.html").write_text("<html></html>")
    client = await start_server(ui_dist_dir=ui_dist)
    response = await client.get("/")
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-cache"


async def test_manifest_is_served_from_the_dist_root_without_caching(start_server, ui_dist) -> None:
    (ui_dist / "manifest.webmanifest").write_text("{}")
    client = await start_server(ui_dist_dir=ui_dist)
    response = await client.get("/manifest.webmanifest")
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-cache"


async def test_missing_manifest_returns_404(start_server, ui_dist) -> None:
    client = await start_server(ui_dist_dir=ui_dist)
    assert (await client.get("/manifest.webmanifest")).status == 404
