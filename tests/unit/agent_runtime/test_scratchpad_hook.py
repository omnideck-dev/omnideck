"""The runner logs a panel to stderr whenever an agent reads or writes its scratchpad."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any

import pytest

from agent_core import ExecutionResult
from agent_runtime import AgentRunRequest
from agents import AgentProfile
from tests.unit.agent_runtime.support import Stores, make_runner, make_runtime


class _Browser:
    @asynccontextmanager
    async def execution(self, **_kwargs: Any):
        yield

    async def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _saved_profile(stores: Stores) -> None:
    stores.profiles.save(AgentProfile(
        id="profile-1", name="Test", provider="ollama", model="test-model", system_prompt="test", skills=[],
    ))


async def _after_tool(stores: Stores, tool_name: str, arguments: dict[str, Any], result: str) -> list[str]:
    seen: list[str] = []

    class _Executor:
        async def execute(self, *, hooks: list[Any], **_kwargs: Any) -> ExecutionResult:
            for hook in hooks:
                seen.append(hook.after_tool(tool_name, arguments, result))
            return ExecutionResult("success")

    runner = make_runner(
        stores,
        browser_runtime=_Browser(),
        hooks=lambda *_args, **_kwargs: [],
        executor=_Executor,
    )
    runtime = make_runtime(runner, stores)
    try:
        handle = await runtime.start(AgentRunRequest(conversation_id="scratch", message="hi", attachments=None, profile_id="profile-1"))
        [record async for record in handle.events()]
    finally:
        await runtime.close()
    return seen


@pytest.mark.unit
async def test_other_tools_pass_through_silently(stores, capsys):
    assert await _after_tool(stores, "open_url", {"url": "http://example.com"}, "ok") == ["ok"]
    assert "Scratchpad" not in capsys.readouterr().err


@pytest.mark.unit
async def test_write_shows_key_and_truncated_value(stores, capsys):
    result = str({"status": "ok", "key": "card_3", "value": "queen"})
    assert await _after_tool(stores, "save_to_scratchpad", {"key": "card_3", "value": "queen" + "x" * 300}, result) == [result]

    err = capsys.readouterr().err
    assert "Scratchpad Write" in err
    assert "card_3" in err
    assert "queen" in err
    assert "…" in err


@pytest.mark.unit
async def test_recall_of_one_key_shows_its_value(stores, capsys):
    result = json.dumps({"status": "ok", "key": "card_3", "value": "queen"})
    assert await _after_tool(stores, "recall_from_scratchpad", {"key": "card_3"}, result) == [result]

    err = capsys.readouterr().err
    assert "Scratchpad Read" in err
    assert "card_3" in err
    assert "queen" in err


@pytest.mark.unit
async def test_recall_of_all_items_lists_them(stores, capsys):
    await _after_tool(stores, "recall_from_scratchpad", {}, json.dumps({"status": "ok", "items": {"a": "1", "b": "2"}}))

    err = capsys.readouterr().err
    assert "2 items" in err
    assert "a:" in err
    assert "b:" in err


@pytest.mark.unit
async def test_recall_of_empty_scratchpad_says_so(stores, capsys):
    await _after_tool(stores, "recall_from_scratchpad", {}, json.dumps({"status": "ok", "items": {}}))

    assert "empty" in capsys.readouterr().err


@pytest.mark.unit
async def test_recall_of_missing_key_says_not_found(stores, capsys):
    await _after_tool(stores, "recall_from_scratchpad", {"key": "missing"}, json.dumps({"status": "not_found", "key": "missing"}))

    err = capsys.readouterr().err
    assert "not found" in err
    assert "missing" in err
