"""Saved and streamed event JSON stays byte-for-byte stable for every payload type."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from events import (
    AgentCompletedPayload,
    AgentEvent,
    AgentStartedPayload,
    CompactionPayload,
    CompactionScope,
    CompactionStats,
    ContentPayload,
    ContextUsagePayload,
    ErrorPayload,
    FileOutputPayload,
    GoalQuestionContext,
    IterationPayload,
    IterationToolCall,
    NudgeQueuedPayload,
    NudgeRemovedPayload,
    SpawnRequestedPayload,
    ToolCallPayload,
    ToolCreatedPayload,
    ToolResultPayload,
    TurnEndPayload,
    UserAttachment,
    UserMessagePayload,
)
from tools import AudioPlaybackPayload, DesktopActivePayload, TerminalOutputPayload
from browser import BrowserScreenshotPayload
from goals import GoalEventPayload, GoalTransitionData, GoalWakeupData

EXPECTED = Path(__file__).with_name("payload_wire_format.json")
QUESTION = GoalQuestionContext(
    type="goal_question", goal_id="goal_1", question_id="q_1", question_revision=2, question="Which?", answer="That",
)

PAYLOADS = {
    "content_minimal": ContentPayload(type="content"),
    "content_full": ContentPayload(type="content", content="Hello", thinking="Hmm", delta=True),
    "turn_end": TurnEndPayload(type="turn_end"),
    "tool_call_minimal": ToolCallPayload(type="tool_call", name="run"),
    "tool_call_full": ToolCallPayload(type="tool_call", name="run", arguments={"cmd": "ls"}),
    "browser_screenshot_minimal": BrowserScreenshotPayload(type="browser_screenshot", url="https://a.test", title="A"),
    "browser_screenshot_full": BrowserScreenshotPayload(
        type="browser_screenshot", url="https://a.test", title="A", screenshot="aGk=", tab_id=3, open_tab_ids=[1, 3],
    ),
    "file_output_minimal": FileOutputPayload(type="file_output", filename="a.csv", content_type="text/csv"),
    "file_output_full": FileOutputPayload(
        type="file_output", filename="a.csv", content_type="text/csv", content="YQ==", path="/home/a.csv",
        tool_call_id="call_1",
    ),
    "tool_created": ToolCreatedPayload(type="tool_created", name="my_tool"),
    "audio_playback": AudioPlaybackPayload(type="audio_playback", content_type="audio/mpeg", content="AAA="),
    "terminal_output_minimal": TerminalOutputPayload(type="terminal_output", cmd_id="c1", cmd="ls"),
    "terminal_output_full": TerminalOutputPayload(
        type="terminal_output", cmd_id="c1", cmd="ls", status="running", stdout="out", stderr="err", exit_code=2,
    ),
    "context_usage_minimal": ContextUsagePayload(
        type="context_usage", context_used=10, context_limit=100, fill_ratio=0.1,
    ),
    "context_usage_full": ContextUsagePayload(
        type="context_usage", context_used=10, context_limit=100, fill_ratio=0.1, compaction_threshold=0.5,
        iteration=2, max_iterations=9,
    ),
    "desktop_active": DesktopActivePayload(type="desktop_active", resolution="1280x720"),
    "agent_started_minimal": AgentStartedPayload(type="agent_started", agent_id="root.a.1", agent_name="A"),
    "agent_started_full": AgentStartedPayload(
        type="agent_started", agent_id="root.a.1", agent_name="A", parent_agent_id="root", instruction="Do it",
        profile_name="coder", correlation_id="corr_1",
    ),
    "agent_completed": AgentCompletedPayload(
        type="agent_completed", agent_id="root.a.1", agent_name="A", status="stopped",
    ),
    "spawn_requested": SpawnRequestedPayload(type="spawn_requested", correlation_id="corr_1"),
    "user_message_minimal": UserMessagePayload(type="user_message", content="Hi"),
    "user_message_full": UserMessagePayload(
        type="user_message", content="Hi",
        attachments=[UserAttachment(filename="a.png", content_type="image/png", path="/home/a.png")],
        context=[QUESTION], is_nudge=True, nudge_id="n_1",
    ),
    "nudge_queued_minimal": NudgeQueuedPayload(type="nudge_queued", nudge_id="n_1", content="Wait"),
    "nudge_queued_full": NudgeQueuedPayload(type="nudge_queued", nudge_id="n_1", content="Wait", context=[QUESTION]),
    "nudge_removed": NudgeRemovedPayload(type="nudge_removed", nudge_id="n_1", reason="returned"),
    "goal_wakeup": GoalEventPayload(
        type="goal", goal_id="goal_1",
        data=GoalWakeupData(kind="wakeup", wake_id="w_1", reason="planned", step="Step one"),
    ),
    "goal_transition_minimal": GoalEventPayload(
        type="goal", goal_id="goal_1", data=GoalTransitionData(kind="completed"),
    ),
    "goal_transition_full": GoalEventPayload(
        type="goal", goal_id="goal_1",
        data=GoalTransitionData(kind="waiting", resume_at="2026-01-02T03:04:05+00:00", question_count=2),
    ),
    "iteration_minimal": IterationPayload(type="iteration", iteration_index=0),
    "iteration_full": IterationPayload(
        type="iteration", iteration_index=1, thinking="Hmm", content="Done",
        tool_calls=[IterationToolCall(id="call_1", name="run", arguments={"cmd": "ls"}), IterationToolCall(name="x")],
        stopped=True,
    ),
    "tool_result_minimal": ToolResultPayload(type="tool_result", tool_name="run", content="ok"),
    "tool_result_full": ToolResultPayload(type="tool_result", tool_call_id="call_1", tool_name="run", content="ok"),
    "compaction_minimal": CompactionPayload(
        type="compaction", kept_from_id="evt_a", kept_to_id="evt_b", summary_text="Summary",
    ),
    "compaction_full": CompactionPayload(
        type="compaction", kept_from_id="evt_a", kept_to_id="evt_b", summary_text="Summary",
        user_intent_summary="Intent",
        stats=CompactionStats(
            context_before=100, context_after=40, context_limit=200, saved_tokens=60, saved_ratio=0.6,
            spanned_seconds=12.5, scope=CompactionScope(user_messages=1, iterations=2, tool_results=3),
            summary_chars=7, summary_tokens=2, summary_lines=1, model="m", input_char_count=400,
            elapsed_seconds=1.5,
        ),
    ),
    "error_minimal": ErrorPayload(type="error", message="Failed"),
    "error_full": ErrorPayload(type="error", message="Failed", retryable=True),
}


def _event(payload: object, model_text: str | None = None) -> AgentEvent:
    return AgentEvent(
        payload=payload, id="evt_1", timestamp=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        agent_name="Agent", agent_id="root.agent.1", depth=1, model_text=model_text,
    )


def _wire(event: AgentEvent) -> dict[str, str]:
    return {
        "events_jsonl": json.dumps(event.to_flat_dict("conv_1"), default=str),
        "ui_stream": json.dumps(event.model_dump(mode="json", exclude_none=True, exclude_defaults=True)),
    }


def _all_wire() -> dict[str, dict[str, str]]:
    wire = {name: _wire(_event(payload)) for name, payload in PAYLOADS.items()}
    wire["user_message_model_text"] = _wire(_event(PAYLOADS["user_message_minimal"], model_text="Shown to model"))
    return wire


@pytest.mark.parametrize("name", sorted(PAYLOADS))
def test_payload_wire_format_is_unchanged(name: str) -> None:
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert _wire(_event(PAYLOADS[name])) == expected[name]


def test_model_text_wire_format_is_unchanged() -> None:
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    event = _event(PAYLOADS["user_message_minimal"], model_text="Shown to model")
    assert _wire(event) == expected["user_message_model_text"]


def test_every_payload_type_is_covered() -> None:
    expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
    assert set(expected) == set(_all_wire())


@pytest.mark.parametrize("name", sorted(PAYLOADS))
def test_loaded_event_keeps_its_payload_class(name: str) -> None:
    event = _event(PAYLOADS[name])
    for loaded in (
        AgentEvent.model_validate(event.model_dump()),
        AgentEvent.model_validate_json(event.model_dump_json()),
        AgentEvent.model_validate(event.model_dump(mode="json", exclude_none=True, exclude_defaults=True)),
    ):
        assert type(loaded.payload) is type(event.payload)
        assert loaded == event
