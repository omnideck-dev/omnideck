"""The runner hands tool results back unchanged, including scratchpad reads and writes."""

from __future__ import annotations

import pytest

from agent_runtime import AgentRunRequest, current_conversation_id
from agents import AgentProfile
from tools import Scratchpad
from tests.e2e._protocol import call_tool
from tests.unit.agent_runtime.support import Stores, make_factory, make_runtime



@pytest.fixture(autouse=True)
def _saved_profile(stores: Stores) -> None:
    stores.profiles.save(AgentProfile(
        id="profile-1", name="Test", provider="ollama", model="test-model", system_prompt="test", skills=[],
    ))


async def _tool_results(stores: Stores, *turns: str) -> list[str]:
    """Run one agent turn per message and return the last turn's tool results."""
    async def open_url(url: str) -> str:
        """Open a web page.

        Args:
            url: The page to open.
        """
        return "ok"

    scratchpad = Scratchpad(stores.files.root, conversation_id=current_conversation_id)
    tools = [open_url, scratchpad.save_to_scratchpad, scratchpad.recall_from_scratchpad]
    runtime = make_runtime(stores, factory=make_factory(stores, base_tools=tools))
    try:
        for turn in turns:
            handle = await runtime.start(AgentRunRequest(
                conversation_id="scratch", message=turn, attachments=None, profile_id="profile-1",
            ))
            events = [record.event async for record in handle.events()]
    finally:
        await runtime.close()
    return [event.payload.content for event in events if event.payload.type == "tool_result"]


@pytest.mark.unit
async def test_other_tool_result_is_unchanged(stores):
    assert await _tool_results(stores, call_tool("open_url", url="http://example.com")) == ["ok"]


@pytest.mark.unit
async def test_long_scratchpad_write_result_is_not_truncated(stores):
    (result,) = await _tool_results(stores, call_tool("save_to_scratchpad", key="card_3", value="queen" + "x" * 300))
    assert result == str({"status": "ok", "key": "card_3", "value": "queen" + "x" * 300})


@pytest.mark.unit
async def test_scratchpad_recall_returns_the_saved_value(stores):
    (result,) = await _tool_results(
        stores, call_tool("save_to_scratchpad", key="card_3", value="queen"),
        call_tool("recall_from_scratchpad", key="card_3"),
    )
    assert result == str({"status": "ok", "key": "card_3", "value": "queen"})
