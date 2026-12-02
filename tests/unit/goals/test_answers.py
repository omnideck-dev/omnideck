"""Goal answers are an ordinary user message, saved when the agent receives it."""

import logging

import pytest

from events import AgentEvent, UserMessagePayload
from agent_runtime import AgentRunRequest, QueuedMessage
from goals import (
    AcceptedGoalAnswer, GoalAnswerRecorder, GoalAnswerSubmission, GoalConflictError, GoalQuestionChange,
    GoalRunExtension, GoalStore,
    answer_message,
)

from tests.held_provider import HeldProvider
from tests.unit.goals.support import make_runtime, waiting


def setup_goal(tmp_path):
    store = GoalStore(tmp_path / "goals")
    goal = waiting(store, store.create("chat", "Find a dentist"), "insurance",
                   "Which insurance plan?")
    answers = GoalAnswerSubmission(goal_id=goal.id, answers=[
        {"question_id": "insurance", "question_revision": 1, "answer": "Aetna Dental PPO"},
    ])
    return store, goal, answers


def answer_request(store, answers):
    message, context, model_text = answer_message(answers.goal_id, store.check_answers("chat", answers))
    return AgentRunRequest("chat", message, None, "assistant", context=context, model_text=model_text)


def runtime_for(tmp_path, store):
    """A runtime whose model calls wait for release, and every event its runs publish."""
    provider = HeldProvider()
    runtime = make_runtime(tmp_path, provider=provider, extensions=[GoalRunExtension(store, enabled=lambda: True)])
    runtime.observe_events(GoalAnswerRecorder(store, lambda: True).handle_event)
    events: list[AgentEvent] = []
    runtime.observe_events(lambda _conversation_id, event: events.append(event))
    return provider, runtime, events


async def test_answers_are_saved_when_they_open_a_run_and_not_before(tmp_path):
    store, goal, answers = setup_goal(tmp_path)
    provider, runtime, _events = runtime_for(tmp_path, store)
    try:
        request = answer_request(store, answers)
        assert store.get(goal.id).questions[0].answers == []
        assert request.message == "Aetna Dental PPO"
        assert request.context[0].question == "Which insurance plan?"
        handle = await runtime.send(request)
        await provider.waiting("chat")
        saved = store.get(goal.id).questions[0]
        assert [answer.answer for answer in saved.answers] == ["Aetna Dental PPO"]
        assert saved.status == "open"
        provider.release("chat")
        await handle.wait()
    finally:
        provider.release("chat")
        await runtime.close()


async def test_queued_answers_are_saved_only_when_the_agent_reads_them(tmp_path):
    store, goal, answers = setup_goal(tmp_path)
    provider, runtime, events = runtime_for(tmp_path, store)
    try:
        handle = await runtime.send(AgentRunRequest("chat", "Continue useful work", None, "assistant"))
        await provider.waiting("chat")
        queued = await runtime.send(answer_request(store, answers))
        assert isinstance(queued, QueuedMessage)
        assert store.get(goal.id).questions[0].answers == []
        provider.release("chat")
        await handle.wait()
        assert [answer.answer for answer in store.get(goal.id).questions[0].answers] == ["Aetna Dental PPO"]
        read = [event.payload for event in events
                if isinstance(event.payload, UserMessagePayload) and event.payload.nudge_id == queued.nudge_id]
        assert len(read) == 1 and read[0].context[0].question_id == "insurance"
        with pytest.raises(GoalConflictError, match="already sent"):
            store.check_answers("chat", answers)
    finally:
        provider.release("chat")
        await runtime.close()


async def test_answers_returned_by_stop_are_never_saved(tmp_path):
    store, goal, answers = setup_goal(tmp_path)
    provider, runtime, _events = runtime_for(tmp_path, store)
    try:
        handle = await runtime.send(AgentRunRequest("chat", "Continue", None, "assistant"))
        await provider.waiting("chat")
        await runtime.send(answer_request(store, answers))
        handle.cancel()
        await handle.wait()
        assert store.get(goal.id).questions[0].answers == []
        assert store.check_answers("chat", answers)
    finally:
        provider.release("chat")
        await runtime.close()


async def test_refused_answer_save_is_logged_and_the_run_continues(tmp_path, caplog):
    store, goal, answers = setup_goal(tmp_path)
    provider, runtime, _events = runtime_for(tmp_path, store)
    try:
        handle = await runtime.send(AgentRunRequest("chat", "Continue", None, "assistant"))
        await provider.waiting("chat")
        await runtime.send(answer_request(store, answers))
        current = store.get(goal.id)
        store.update_questions(goal.id, [GoalQuestionChange(id="insurance", status="withdrawn")],
                               current.revision, claim_id=current.claim.id)
        with caplog.at_level(logging.WARNING, logger="goals._answers"):
            provider.release("chat")
            assert (await handle.wait()).status == "success"
        assert "were not saved" in caplog.text
        assert all(not question.answers for question in store.get(goal.id).questions)
    finally:
        provider.release("chat")
        await runtime.close()


def test_check_answers_refuses_changed_questions_without_saving(tmp_path):
    store, goal, answers = setup_goal(tmp_path)
    answers.answers[0].question_revision = 2
    with pytest.raises(GoalConflictError, match="question changed"):
        store.check_answers("chat", answers)
    assert store.get(goal.id).questions[0].answers == []


def test_save_answers_skips_answers_already_saved(tmp_path):
    store, goal, answers = setup_goal(tmp_path)
    assert len(store.save_answers("chat", answers)) == 1
    assert store.save_answers("chat", answers) == []
    assert len(store.get(goal.id).questions[0].answers) == 1


def test_answer_message_keeps_typed_text_and_gives_the_model_each_question():
    accepted = [
        AcceptedGoalAnswer(question_id="stubhub", question_revision=3, answer="Yes", question="Unsubscribe from StubHub?"),
        AcceptedGoalAnswer(question_id="wells_fargo", question_revision=1, answer="Only fraud alerts",
                           question="Keep Wells Fargo alerts?"),
    ]
    content, context, model_text = answer_message("g", accepted)
    assert content == "Yes\n\nOnly fraud alerts"
    assert [item.question_id for item in context] == ["stubhub", "wells_fargo"]
    assert model_text == (
        "[Answers to your goal questions]\n"
        'Question stubhub: "Unsubscribe from StubHub?"\n'
        "Answer: Yes\n"
        "\n"
        'Question wells_fargo: "Keep Wells Fargo alerts?"\n'
        "Answer: Only fraud alerts"
    )
