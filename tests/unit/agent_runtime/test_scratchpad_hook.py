"""The runner logs a panel to stderr whenever an agent reads or writes its scratchpad."""

from __future__ import annotations

import pytest

from agent_runtime import AgentRunRequest, current_conversation_id
from agents import AgentProfile
from tools import Scratchpad
from tests.e2e._protocol import call_tool
from tests.unit.agent_runtime.support import Stores, make_factory, make_runner, make_runtime



@pytest.fixture(autouse=True)
def _saved_profile(stores: Stores) -> None:
    stores.profiles.save(AgentProfile(
        id="profile-1", name="Test", provider="ollama", model="test-model", system_prompt="test", skills=[],
    ))


async def _tool_results(stores: Stores, capsys, *turns: str) -> list[str]:
    """Run one agent turn per message and return the last turn's tool results and only its stderr."""
    async def open_url(url: str) -> str:
        """Open a web page.

        Args:
            url: The page to open.
        """
        return "ok"

    scratchpad = Scratchpad(stores.files.root, conversation_id=current_conversation_id)
    tools = [open_url, scratchpad.save_to_scratchpad, scratchpad.recall_from_scratchpad]
    runner = make_runner(stores, factory=make_factory(stores, base_tools=tools))
    runtime = make_runtime(runner, stores)
    try:
        for turn in turns:
            capsys.readouterr()
            handle = await runtime.start(AgentRunRequest(
                conversation_id="scratch", message=turn, attachments=None, profile_id="profile-1",
            ))
            events = [record.event async for record in handle.events()]
    finally:
        await runtime.close()
    return [event.payload.content for event in events if event.payload.type == "tool_result"]


@pytest.mark.unit
async def test_other_tools_pass_through_silently(stores, capsys):
    assert await _tool_results(stores, capsys, call_tool("open_url", url="http://example.com")) == ["ok"]
    assert "Scratchpad" not in capsys.readouterr().err


@pytest.mark.unit
async def test_write_shows_key_and_truncated_value(stores, capsys):
    (result,) = await _tool_results(stores, capsys, call_tool("save_to_scratchpad", key="card_3", value="queen" + "x" * 300))
    assert result == str({"status": "ok", "key": "card_3", "value": "queen" + "x" * 300})

    err = capsys.readouterr().err
    assert "Scratchpad Write" in err
    assert "card_3" in err
    assert "queen" in err
    assert "…" in err


@pytest.mark.unit
async def test_recall_of_one_key_shows_its_value(stores, capsys):
    (result,) = await _tool_results(
        stores, capsys, call_tool("save_to_scratchpad", key="card_3", value="queen"),
        call_tool("recall_from_scratchpad", key="card_3"),
    )
    assert result == str({"status": "ok", "key": "card_3", "value": "queen"})

    err = capsys.readouterr().err
    assert "Scratchpad Read" in err
    assert "card_3" in err
    assert "queen" in err


@pytest.mark.unit
async def test_recall_of_all_items_lists_them(stores, capsys):
    await _tool_results(
        stores, capsys,
        call_tool("save_to_scratchpad", key="a", value="1") + call_tool("save_to_scratchpad", key="b", value="2"),
        call_tool("recall_from_scratchpad"),
    )

    err = capsys.readouterr().err
    assert "2 items" in err
    assert "a:" in err
    assert "b:" in err


@pytest.mark.unit
async def test_recall_of_empty_scratchpad_says_so(stores, capsys):
    await _tool_results(stores, capsys, call_tool("recall_from_scratchpad"))

    assert "empty" in capsys.readouterr().err


@pytest.mark.unit
async def test_recall_of_missing_key_says_not_found(stores, capsys):
    await _tool_results(stores, capsys, call_tool("recall_from_scratchpad", key="missing"))

    err = capsys.readouterr().err
    assert "not found" in err
    assert "missing" in err
