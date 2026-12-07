"""Long compaction input is summarized in chunks that never split a tool call from its results."""

from __future__ import annotations

from typing import Any

import pytest

from events import CompactionPayload
from tests.unit.agent_runtime.compaction_support import (
    MainModel, SummaryModel, completed, configure_summary_model, run_turns, save_profile, seed, started, step, tool, user,
)


def _results(step_id: str, *names: str) -> list[dict[str, Any]]:
    return [tool(f"{step_id}-r{n}", name, f"output of {name} " * 5, 10, f"{step_id}-{name}") for n, name in enumerate(names)]


async def _compact(stores, *body: dict[str, Any], num_ctx: int = 100) -> tuple[list[str], CompactionPayload]:
    configure_summary_model(stores, {"num_ctx": num_ctx})
    save_profile(stores)
    seed(
        stores,
        started("as1"),
        user("u1", "Audit the repo", 1),
        *body,
        step("last", 20, content="Done"),
        step("final", 21, content="Reported"),
        completed("ac1", 22),
    )
    summary = SummaryModel()
    (turn,) = await run_turns(stores, MainModel(), summary, "Anything else?")
    (payload,) = turn.payloads("compaction")
    return summary.summary_texts(), payload


@pytest.mark.unit
async def test_short_input_is_summarized_in_one_call(stores):
    texts, payload = await _compact(stores, step("i1", 5, content="Read the readme"), num_ctx=32768)

    assert len(texts) == 1
    assert payload.summary_text == "summary 1"


@pytest.mark.unit
async def test_long_input_is_chunked_then_merged(stores):
    texts, payload = await _compact(
        stores,
        step("i1", 5, content="a" * 80),
        step("i2", 6, content="b" * 80),
        step("i3", 7, content="c" * 80),
        step("i4", 8, content="d" * 80),
    )

    *chunks, merge = texts
    assert len(chunks) >= 2
    assert all(f"[Summary of part {n}/{len(chunks)}]" in merge for n in range(1, len(chunks) + 1))
    assert payload.summary_text == f"summary {len(texts)}"
    joined = "".join(chunks)
    assert all(letter * 80 in joined for letter in "abcd")


@pytest.mark.unit
async def test_tool_results_stay_in_the_chunk_of_their_call(stores):
    texts, _ = await _compact(
        stores,
        step("i1", 5, content="x" * 80),
        step("i2", 6, tools=("t1", "t2", "t3", "t4", "t5")),
        *_results("i2", "t1", "t2", "t3", "t4", "t5"),
        step("i3", 11, content="y" * 80),
        step("i4", 12, tools=("grep",)),
        *_results("i4", "grep"),
    )

    *chunks, _merge = texts
    assert len(chunks) >= 2
    for chunk in chunks:
        if "Tool (" in chunk:
            assert "[Called:" in chunk
            assert chunk.index("[Called:") < chunk.index("Tool (")
    (holder,) = [chunk for chunk in chunks if "Tool (t1)" in chunk]
    assert all(f"Tool (t{n})" in holder for n in range(1, 6))
    (grep_chunk,) = [chunk for chunk in chunks if "Tool (grep)" in chunk]
    assert "[Called: grep" in grep_chunk
