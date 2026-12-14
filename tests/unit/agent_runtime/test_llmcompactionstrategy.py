"""LLM compaction during real turns: what the summary model is asked, and what the run publishes."""

from __future__ import annotations

import pytest

from providers import ModelInfo, ProviderError
from utility_models import OUTPUT_CAPS
from tests.unit.agent_runtime.compaction_support import (
    CONVERSATION, SUMMARY_OPTIONS, MainModel, Providers, SummaryModel, completed, compaction,
    configure_summary_model, notice, reply, run_turns, save_profile, seed, started, step, tool, user,
)


@pytest.fixture(autouse=True)
def _profile(stores) -> None:
    save_profile(stores)


def _planning_turn() -> MainModel:
    return MainModel(
        reply("Looked at the calendar", ("lookup", {"topic": "venues"})),
        reply("Here is the plan", ("lookup", {"topic": "dates"})),
        reply("Booked the venue", ("lookup", {"topic": "booking"})),
        reply("Invites are ready."),
    )


def _seed_one_task(stores) -> list[dict]:
    return seed(
        stores,
        started("as1"),
        user("u1", "Plan the reunion", 1),
        step("i1", 5, content="Looked at the calendar"),
        step("i2", 10, tools=("lookup",)),
        tool("t2", "lookup", "venues.csv has 12 rows", 15, "i2-lookup"),
        step("i3", 65, content="Here is the plan"),
        step("i4", 70, content="Booked the venue"),
        completed("ac1", 71),
    )


@pytest.mark.unit
async def test_compaction_summarizes_old_steps_with_the_configured_model(stores):
    configure_summary_model(stores)
    main, summary = _planning_turn(), SummaryModel("The user is planning a reunion.")
    providers = Providers(main, summary)

    (turn,) = await run_turns(stores, main, summary, "Plan the reunion", providers=providers)

    (request,) = summary.requests
    assert "summary-provider" in providers.asked
    assert request["model"] == "settings-model"
    assert request["options"] == {**SUMMARY_OPTIONS, "num_predict": OUTPUT_CAPS["compaction"]}
    assert request["think"] is False
    text = summary.texts()[0]
    assert "Assistant: Looked at the calendar" in text
    assert "[Called: lookup" in text
    assert "Tool (lookup): venues.csv has 12 rows" in text
    assert "Here is the plan" not in text
    assert "Plan the reunion" not in text

    (payload,) = turn.payloads("compaction")
    assert payload.summary_text == "The user is planning a reunion."
    assert payload.kept_from_id == turn.ids("iteration")[1]
    assert payload.kept_to_id == turn.ids("tool_result")[-1]
    assert payload.user_intent_summary is None
    persisted = [event for event in stores.files.load_events(CONVERSATION) if event["type"] == "compaction"]
    assert [event["id"] for event in persisted] == turn.ids("compaction")

    after = main.sees(-1)
    assert "The user is planning a reunion." in after
    assert "Here is the plan" in after
    assert "Hall A is booked" in after
    assert "venues.csv has 12 rows" not in after


@pytest.mark.unit
async def test_compaction_payload_reports_what_was_compacted(stores):
    configure_summary_model(stores)
    _seed_one_task(stores)
    summary_text = "line one\nline two\nline three"

    (turn,) = await run_turns(stores, MainModel(), SummaryModel(summary_text, "Intent."), "Send the invites")

    stats = turn.payloads("compaction")[0].stats
    assert stats.scope.user_messages == 1
    assert stats.scope.iterations == 2
    assert stats.scope.tool_results == 1
    assert stats.spanned_seconds == pytest.approx(15.0)
    assert stats.model == "settings-model"
    assert stats.input_char_count == len("Looked at the calendar") + len("venues.csv has 12 rows")
    assert stats.elapsed_seconds >= 0
    assert (stats.summary_chars, stats.summary_tokens, stats.summary_lines) == (28, 7, 3)
    assert stats.context_limit == 1000
    assert stats.context_before >= stats.context_limit * 0.01
    assert stats.context_after == stats.context_before - stats.input_char_count // 4 + 7
    assert stats.saved_tokens == stats.context_before - stats.context_after


@pytest.mark.unit
async def test_compaction_only_adds_its_event_to_history(stores):
    """Compaction publishes one event; it never rewrites or drops what the conversation already holds."""
    configure_summary_model(stores)
    seeded = _seed_one_task(stores)

    (turn,) = await run_turns(stores, MainModel(), SummaryModel("Summary.", "Intent."), "Send the invites")

    persisted = stores.files.load_events(CONVERSATION)
    assert persisted[:len(seeded)] == seeded
    published = {event.id for event in turn.events}
    assert all(event["id"] in published for event in persisted[len(seeded):])
    assert [event["type"] for event in persisted].count("compaction") == 1


@pytest.mark.unit
async def test_compaction_without_a_configured_model_does_nothing(stores):
    _seed_one_task(stores)
    main, summary = MainModel(), SummaryModel("Summary.")
    providers = Providers(main, summary)

    (turn,) = await run_turns(stores, main, summary, "Send the invites", providers=providers)

    assert summary.requests == []
    assert "summary-provider" not in providers.asked
    assert turn.payloads("compaction") == []
    assert all(event["type"] != "compaction" for event in stores.files.load_events(CONVERSATION))
    assert "Looked at the calendar" in main.sees(0)


@pytest.mark.unit
async def test_compaction_failure_ends_the_turn_with_a_user_facing_message(stores):
    configure_summary_model(stores)
    _seed_one_task(stores)
    main = MainModel()
    summary = SummaryModel(error=ProviderError("rate limited (status code: 429)", retryable=True))

    (turn,) = await run_turns(stores, main, summary, "Send the invites")

    (error,) = turn.payloads("error")
    assert error.retryable is True
    assert "settings-model" in error.message
    assert "rate limited" in error.message
    assert "Settings" in error.message
    assert main.requests == []
    assert turn.payloads("compaction") == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("summary", "detail", "advice"),
    [
        (
            SummaryModel("## Completed Work\n- Booked", done_reason="length"),
            "hit its output limit",
            "raise the compaction model's Max Output or pick a model with a larger output limit",
        ),
        (SummaryModel("  "), "returned an empty summary", "pick a different compaction model"),
    ],
)
async def test_a_cut_off_or_empty_summary_keeps_the_history(stores, summary, detail, advice):
    configure_summary_model(stores)
    seeded = _seed_one_task(stores)
    main = MainModel()

    (turn,) = await run_turns(stores, main, summary, "Send the invites")

    (error,) = turn.payloads("error")
    assert detail in error.message
    assert advice in error.message
    assert "valid key" not in error.message
    assert main.requests == []
    assert turn.payloads("compaction") == []
    assert stores.files.load_events(CONVERSATION)[:len(seeded)] == seeded
    assert all(event["type"] != "compaction" for event in stores.files.load_events(CONVERSATION))


@pytest.mark.unit
async def test_prior_summary_is_passed_once_and_not_counted_again(stores):
    configure_summary_model(stores)
    seed(
        stores,
        started("as1"),
        user("u1", "Plan the reunion", 1),
        step("i1", 5, content="Old step"),
        step("i2", 10, content="Kept step"),
        compaction("c1", "Earlier work on venues.", "i2", "i2", 12),
        step("i3", 20, content="Newer step"),
        step("i4", 30, content="Latest step"),
        step("i5", 40, content="Final step"),
        completed("ac1", 41),
    )
    main, summary = MainModel(), SummaryModel("Merged summary.", "Intent.")

    (turn,) = await run_turns(stores, main, summary, "Send the invites")

    (text,) = summary.summary_texts()
    assert text.startswith("PRIOR SUMMARY")
    assert text.count("Earlier work on venues.") == 1
    new_part = text.split("NEW MESSAGES since last compaction:")[1]
    assert "Earlier work on venues." not in new_part
    assert "Assistant: Kept step" in new_part
    assert "Assistant: Newer step" in new_part
    assert "Old step" not in text
    (payload,) = turn.payloads("compaction")
    assert payload.kept_from_id == "i4"
    assert payload.stats.scope.iterations == 1
    assert payload.stats.scope.user_messages == 0
    assert "Merged summary." in main.sees(0)
    assert "Earlier work on venues." not in main.sees(0)


@pytest.mark.unit
async def test_kept_bounds_and_scope_span_turns_and_profile_switches(stores):
    configure_summary_model(stores)
    save_profile(stores, "small_window")
    seed(
        stores,
        started("as1", 0, "root.agent.turn1", "CODE_EXPERT"),
        user("u1", "Fix the bug", 1, "root.agent.turn1"),
        step("i1", 5, content="Found it", agent_id="root.agent.turn1"),
        completed("ac1", 6, "root.agent.turn1", "CODE_EXPERT"),
        started("as2", 60, "root.agent.turn2", "SMALL_WINDOW"),
        user("u2", "Now add a test", 60, "root.agent.turn2"),
        step("i2", 65, content="Added the test", agent_id="root.agent.turn2"),
        completed("ac2", 66, "root.agent.turn2", "SMALL_WINDOW"),
        started("as3", 120, "root.agent.turn3", "SMALL_WINDOW"),
        user("u3", "Run it", 120, "root.agent.turn3"),
        step("i3", 125, content="It passes", agent_id="root.agent.turn3"),
        completed("ac3", 126, "root.agent.turn3", "SMALL_WINDOW"),
    )

    (turn,) = await run_turns(
        stores, MainModel(), SummaryModel("Summary.", "Intent."), "Ship it", profile_id="small_window",
    )

    (payload,) = turn.payloads("compaction")
    assert payload.kept_from_id == "i2"
    assert payload.kept_to_id == turn.ids("user_message")[-1]
    assert payload.stats.scope.user_messages == 2
    assert payload.stats.scope.iterations == 1


def _listed_model(*controls: str) -> ModelInfo:
    return ModelInfo(name="settings-model", request_format="ollama", inference_controls=["num_ctx", *controls])


@pytest.mark.unit
async def test_intent_merge_reads_user_messages_only_and_skips_app_notices(stores):
    configure_summary_model(stores)
    seed(
        stores,
        started("as1"),
        user("u1", "Plan the reunion", 1),
        notice("n1", "A run started.", 2),
        step("i1", 5, content="Looked at dates"),
        user("u2", "Use the park", 10),
        step("i2", 15, content="Booked the park"),
        step("i3", 20, content="All set"),
        completed("ac1", 21),
    )
    summary = SummaryModel("Summary.", "The user wants a reunion in the park.", models=[_listed_model("temperature")])
    main = MainModel()

    (turn,) = await run_turns(stores, main, summary, "Send the invites")

    assert len(summary.requests) == 2
    (intent_text,) = summary.intent_texts()
    assert intent_text == summary.texts()[1]
    assert "--- Message 1 ---\nPlan the reunion" in intent_text
    assert "--- Message 2 ---\nUse the park" in intent_text
    assert "--- Message 3 ---\nSend the invites" in intent_text
    assert "Message 4" not in intent_text
    assert "A run started." not in intent_text
    assert summary.requests[1]["options"]["temperature"] == 0
    assert turn.payloads("compaction")[0].user_intent_summary == "The user wants a reunion in the park."
    assert "[User intent history]\\nThe user wants a reunion in the park." in main.sees(0)


@pytest.mark.unit
async def test_intent_merge_leaves_out_temperature_for_a_model_that_does_not_accept_it(stores):
    configure_summary_model(stores)
    seed(
        stores,
        started("as1"),
        user("u1", "Plan the reunion", 1),
        step("i1", 5, content="Looked at dates"),
        user("u2", "Use the park", 10),
        step("i2", 15, content="Booked the park"),
        step("i3", 20, content="All set"),
        completed("ac1", 21),
    )
    summary = SummaryModel("Summary.", "The user wants a reunion in the park.", models=[_listed_model("reasoning_effort")])

    await run_turns(stores, MainModel(), summary, "Send the invites")

    assert len(summary.requests) == 2
    assert "temperature" not in summary.requests[1]["options"]
