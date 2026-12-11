"""The agent's view of a goal: the whole goal in the words of its tools."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from goals import Goal, GoalStep, GoalStore

from tests.unit.goals.support import goal_tools, wake_tools


def goal_context(item: Goal, *, claim_id: str = "claim", wake: bool = False) -> dict:
    """Read a saved goal with the agent's read_goal tool, in a chat turn or in the goal's wake run."""
    with TemporaryDirectory() as folder:
        path = Path(folder) / item.conversation_id / "goals" / item.id / "goal.json"
        path.parent.mkdir(parents=True)
        path.write_text(item.model_dump_json())
        store = GoalStore(Path(folder))
        tools = asyncio.run(wake_tools(store, item) if wake else goal_tools(store, item, claim_id))
        return json.loads(asyncio.run(tools["read_goal"]()))


def goal(**fields) -> Goal:
    return Goal(conversation_id="chat", objective="Book the park pavilion for the reunion",
                **fields)


def in_days(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def test_wake_run_view_hides_held_next_action():
    view = goal_context(goal(next={"kind": "wake", "at": in_days(-1)}), wake=True)
    assert "next_action" not in view


def test_chat_turn_view_shows_next_action():
    due = goal(next={"kind": "wake", "at": in_days(-1)})
    assert goal_context(due)["next_action"] == {"action": "continue"}
    later = {"kind": "wake", "at": in_days(3)}
    scheduled = goal_context(goal(next=later))["next_action"]
    assert scheduled["action"] == "schedule"
    assert set(scheduled) == {"action", "at"}
    assert goal_context(goal(next={"kind": "wait", "question_ids": ["day"]}))["next_action"] == {
        "action": "wait_for_input", "question_ids": ["day"],
    }
    assert goal_context(goal(next={"kind": "done", "outcome": "Booked June 14."}))["next_action"] == {
        "action": "complete", "outcome": "Booked June 14.",
    }


def test_view_has_no_next_action_when_the_agent_did_not_choose():
    view = goal_context(goal(next={"kind": "wait"}))
    assert "next_action" not in view


def test_view_shows_error_pause_and_cancel():
    errored = goal_context(goal(next={"kind": "error", "message": "Rate limit reached (429)."}, paused=True))
    assert errored["error"] == "Rate limit reached (429)."
    assert errored["paused"] is True
    assert "next_action" not in errored
    cancelled = goal_context(goal(next={"kind": "cancelled"}))
    assert cancelled["cancelled"] is True
    assert "next_action" not in cancelled
    plain = goal_context(goal())
    assert not {"error", "paused", "cancelled"} & plain.keys()


def test_view_has_now_and_note_and_no_storage_words():
    item = goal(
        summary="The pavilion costs $80 a day.", note="Called the parks office.",
        history_count=1100, last_run_id="run-secret",
    )
    view = goal_context(item, claim_id="private-claim")
    assert view["note"] == "Called the parks office."
    assert view["summary"] == "The pavilion costs $80 a day."
    now = datetime.fromisoformat(view["now"].split(" ")[0])
    assert now.utcoffset() is not None
    assert abs(now - datetime.now(timezone.utc)) < timedelta(minutes=2)
    serialized = json.dumps(view)
    for word in ("revision", "claim", "wake", "status_reason", "history_count", "private-claim", "run-secret",
                 "conversation_id", "profile_id", "known_facts"):
        assert word not in serialized
    assert '"status"' not in json.dumps({key: value for key, value in view.items() if key not in {"plan", "questions"}})


def test_view_leaves_out_an_empty_summary_and_note():
    view = goal_context(goal())
    assert "summary" not in view and "note" not in view
    assert view["plan"] == [] and view["questions"] == []


def test_view_keeps_full_plan_and_marks_new_answers():
    item = goal(
        plan=[GoalStep(id="check", title="Check the pavilion price", status="done", notes="Confirmed $80"),
              GoalStep(id="book", title="Book the pavilion", depends_on=["check"])],
        questions=[{
            "id": "day", "question": "Which Saturday?", "label": "Picnic day", "status": "open", "revision": 2,
            "reviewed_answer_count": 1, "choices": ["June 14", "June 21"], "answers": [
                {"question_id": "day", "question_revision": 1, "answer": "Afternoons only"},
                *[{"question_id": "day", "question_revision": 2, "answer": f"Correction {i}"} for i in range(3)],
            ],
        }],
    )
    view = goal_context(item)
    assert [GoalStep.model_validate(step) for step in view["plan"]] == item.plan
    assert view["plan"][1] == {"id": "book", "title": "Book the pavilion", "depends_on": ["check"]}
    question = view["questions"][0]
    assert question["label"] == "Picnic day"
    assert question["choices"] == ["June 14", "June 21"]
    assert question["answers"][0] == {"answer": "Afternoons only"}
    assert question["answers"][1:] == [{"answer": f"Correction {i}", "new": True} for i in range(3)]
    assert "revision" not in question and "reviewed_answer_count" not in question


def test_view_lists_open_questions_only():
    item = goal(questions=[
        {"id": "day", "label": "day", "question": "Which Saturday?", "status": "resolved"},
        {"id": "budget", "label": "budget", "question": "What is the budget?", "status": "open"},
        {"id": "venue", "label": "venue", "question": "Indoor or outdoor?", "status": "withdrawn"},
    ])
    assert [question["id"] for question in goal_context(item)["questions"]] == ["budget"]
