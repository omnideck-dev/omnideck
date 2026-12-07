"""update_goal_questions: changes by ID, question versions and answers."""

import json

import pytest

from goals import GoalAnswerSubmission, GoalStore

from tests.unit.goals.support import call, create, question, wake_tools


@pytest.fixture
async def owned(tmp_path):
    store = GoalStore(tmp_path / "goals")
    goal = create(store)
    return store, goal, await wake_tools(store, goal)


async def change(tools, *changes):
    await tools["read_goal"]()
    return await call(tools["update_goal_questions"], changes=list(changes))


async def test_unchanged_question_keeps_version_and_answer_sends(owned):
    store, goal, tools = owned
    day = {"id": "day", "label": "day", "question": "Which Saturday works?", "choices": ["June 14", "June 21"]}
    assert await change(tools, day) == "Saved."
    seen = store.get(goal.id).questions[0].revision
    assert await change(tools, day) == "Saved."
    assert store.get(goal.id).questions[0].revision == seen
    accepted = store.save_answers("chat", GoalAnswerSubmission(goal_id=goal.id, answers=[
        {"question_id": "day", "question_revision": seen, "answer": "June 14"},
    ]))
    assert [item.answer for item in accepted] == ["June 14"]


async def test_question_text_change_raises_version(owned):
    store, goal, tools = owned
    await change(tools, {"id": "day", "label": "day", "question": "Which Saturday works?"})
    await change(tools, {"id": "day", "label": "day", "question": "Which Saturday in June works?"})
    assert store.get(goal.id).questions[0].revision == 2


async def test_question_status_change_keeps_text_and_choices(owned):
    store, goal, tools = owned
    await change(tools, {"id": "day", "label": "day", "question": "Which Saturday works?", "choices": ["June 14", "June 21"]})
    await change(tools, {"id": "budget", "label": "budget", "question": "What is the budget?"})
    await change(tools, {"id": "day", "status": "resolved"})
    resolved = question(store, goal.id, "day")
    assert resolved.status == "resolved"
    assert resolved.question == "Which Saturday works?"
    assert resolved.choices == ["June 14", "June 21"]
    assert [(item.id, item.status) for item in store.get(goal.id).questions] == [("day", "resolved"), ("budget", "open")]


async def test_new_question_requires_text(owned):
    store, goal, tools = owned
    assert await change(tools, {"id": "day", "status": "open"}) == "Error: New question 'day' needs its text."
    assert store.get(goal.id).questions == []


async def test_resolved_question_can_be_reopened_with_its_saved_text(owned):
    store, goal, tools = owned
    await change(tools, {"id": "day", "label": "day", "question": "Which Saturday works?"})
    await change(tools, {"id": "day", "status": "withdrawn"})
    await change(tools, {"id": "day", "status": "open"})
    question = store.get(goal.id).questions[0]
    assert question.question == "Which Saturday works?" and question.status == "open"


async def test_listing_a_question_marks_its_answers_read(owned):
    store, goal, tools = owned
    await change(tools, {"id": "day", "label": "day", "question": "Which Saturday works?"})
    store.save_answers("chat", GoalAnswerSubmission(goal_id=goal.id, answers=[
        {"question_id": "day", "question_revision": 1, "answer": "June 14"},
    ]))
    view = json.loads(await tools["read_goal"]())
    assert view["questions"][0]["answers"] == [{"answer": "June 14", "new": True}]
    await call(tools["update_goal_questions"], changes=[{"id": "day"}])
    view = json.loads(await tools["read_goal"]())
    assert view["questions"][0]["answers"] == [{"answer": "June 14"}]
    assert store.get(goal.id).questions[0].revision == 1


async def test_question_change_errors_are_text(owned):
    store, goal, tools = owned
    assert await change(tools) == "Error: Send at least one question change."
    duplicate = await change(tools, {"id": "day", "label": "day", "question": "A?"}, {"id": "day", "label": "day", "question": "B?"})
    assert duplicate == "Error: Question IDs must be unique within an update."
    assert store.get(goal.id).revision == goal.revision
