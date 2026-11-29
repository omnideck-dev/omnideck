"""The runner's own hooks: iteration budget, loop nudges, large tool results and model logging."""

from __future__ import annotations

import logging
import os
import re
import stat
import time
from pathlib import Path
from typing import Any


from agent_runtime import AgentFactory, AgentRunRequest
from agents import AgentProfile
from llm import ChatMessage, ChatResponse, ToolCall, ToolCallFunction
from tools import MemoryStore
from tests.unit.agent_runtime.support import fixed_categories, make_runner, make_runtime, make_stores


class _Script:
    def __init__(self, *responses: ChatResponse) -> None:
        self._responses = list(responses)

    async def chat(self, **_kwargs: Any) -> ChatResponse:
        return self._responses.pop(0)

    async def chat_stream(self, **kwargs: Any):
        yield await self.chat(**kwargs)


def _call(name: str, **arguments: Any) -> ChatResponse:
    return ChatResponse(message=ChatMessage(content=None, tool_calls=[
        ToolCall(id="", function=ToolCallFunction(name=name, arguments=arguments)),
    ]), done_reason="tool_calls")


def _say(text: str) -> ChatResponse:
    return ChatResponse(message=ChatMessage(content=text), done_reason="stop")


async def lookup(term: str) -> str:
    """Look up a term.

    Args:
        term: The term to look up.
    """
    return f"{term}: found"


async def dump() -> str:
    """Return a very long report."""
    return "α😄report\n" * 4000


async def _run(tmp_path: Path, provider: _Script, *, spill_dir: Path | None = None, **profile: Any) -> list[dict]:
    stores = make_stores(tmp_path)
    stores.profiles.save(AgentProfile(id="p", name="P", provider="script", model="m", **profile))
    factory = AgentFactory(
        profiles=stores.profiles, skills=stores.skills, tool_categories=fixed_categories(), base_tools=[lookup, dump],
        memory=MemoryStore(tmp_path / "memory.json"), get_provider=lambda _name: provider,
    )
    runner = make_runner(stores, factory=factory, spill_dir=spill_dir or tmp_path)
    runtime = make_runtime(runner, stores, resolve_profile=factory.resolve_profile)
    try:
        handle = await runtime.start(AgentRunRequest("chat", "Go", None, "p"))
        assert (await handle.wait()).status == "success"
    finally:
        await runtime.close()
    return stores.files.load_events("chat")


def _user_messages(events: list[dict]) -> list[str]:
    return [event["content"] for event in events if event["type"] == "user_message"]


def _tool_results(events: list[dict]) -> list[str]:
    return [event["content"] for event in events if event["type"] == "tool_result"]


async def test_budget_nudges_once_after_the_profile_limit(tmp_path):
    events = await _run(
        tmp_path, _Script(_call("lookup", term="a"), _call("lookup", term="b"), _call("lookup", term="c"), _say("Done")),
        max_iterations=2,
    )
    nudges = [text for text in _user_messages(events) if "budget exhausted" in text]
    assert nudges == ["Tool call budget exhausted (2 iterations). Wrap up and respond with the information you have."]


async def test_no_budget_nudge_without_a_limit(tmp_path):
    events = await _run(tmp_path, _Script(*[_call("lookup", term=str(i)) for i in range(4)], _say("Done")))
    assert _user_messages(events) == ["Go"]


async def test_ten_identical_rounds_get_a_loop_nudge(tmp_path):
    events = await _run(tmp_path, _Script(*[_call("lookup", term="same") for _ in range(10)], _say("Done")))
    assert [text for text in _user_messages(events) if "repeating the same tool call" in text] != []


async def test_large_tool_result_is_saved_whole_and_previewed(tmp_path):
    spill = tmp_path / "spill"
    spill.mkdir()
    events = await _run(tmp_path, _Script(_call("dump"), _say("Done")), spill_dir=spill, context_window=4096)
    (notice,) = _tool_results(events)
    path = Path(re.search(r"temporary file: (.+)\n", notice)[1])
    assert path.parent == spill
    assert path.read_text() == await dump()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "Preview (incomplete)" in notice
    assert len(notice.encode()) < 1200


async def test_saving_a_large_result_removes_old_saved_results(tmp_path):
    stale = tmp_path / "omnideck-tool-result-old.txt"
    stale.write_text("old")
    old = time.time() - 2 * 60 * 60
    os.utime(stale, (old, old))
    await _run(tmp_path, _Script(_call("dump"), _say("Done")), context_window=4096)
    assert not stale.exists()


async def test_large_result_stays_out_of_history_when_it_cannot_be_saved(tmp_path, monkeypatch):
    def fail(**_kwargs: Any):
        raise OSError("disk full")

    monkeypatch.setattr("tempfile.NamedTemporaryFile", fail)
    events = await _run(tmp_path, _Script(_call("dump"), _say("Done")), context_window=4096)
    (result,) = _tool_results(events)
    assert "could not be saved" in result
    assert len(result) < 512


async def test_model_calls_are_logged_at_debug_level(tmp_path, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    await _run(tmp_path, _Script(_call("lookup", term="a"), _say("Done")))
    logged = capsys.readouterr().err
    assert "before_model" in logged and "after_model" in logged
