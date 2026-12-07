"""Conversation goal assignment, editing, and user controls."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from functools import wraps

from aiohttp import web
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from agent_runtime import AgentRunRequest
from goals import GoalAnswerSubmission, GoalConflictError, GoalNotFoundError, GoalStateError, GoalStep, answer_message
from server._agent_run_routes import send_and_reply
from server._goals import GOAL_CONTROLS_KEY, GOAL_STORE_KEY
from server._stores import CONVERSATION_FILES_KEY, SETTINGS_KEY


class GoalAssignment(BaseModel):
    """A user's goal and the boundaries for pursuing it."""

    model_config = ConfigDict(extra="forbid")
    objective: str = Field(min_length=1, max_length=20000)
    profile_id: str | None = None


class GoalEdit(BaseModel):
    """A revision-checked edit shared by the user and the agent."""

    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)
    objective: str = Field(default="", min_length=1, max_length=20000)
    plan: list[GoalStep] = Field(default_factory=list, max_length=500)


class GoalControl(BaseModel):
    """A user control, optionally naming the goal the user saw and the agent picked in the chat."""

    model_config = ConfigDict(extra="forbid")
    goal_id: str | None = None
    profile_id: str | None = None


class GoalReopen(BaseModel):
    """What still needs doing, sent into the chat as the user's message."""

    model_config = ConfigDict(extra="forbid")
    goal_id: str | None = None
    text: str = Field(min_length=1, max_length=20000)
    profile_id: str | None = None

    @field_validator("text")
    @classmethod
    def text_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Say what still needs doing")
        return value.strip()


class GoalAnswers(GoalAnswerSubmission):
    """Answers to a goal's questions, sent as the user's chat message."""

    profile_id: str | None = None


Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


def _saved_profile(request: web.Request, conversation_id: str) -> str | None:
    return request.app[CONVERSATION_FILES_KEY].load_conversation_profile(conversation_id)


def _require_enabled(request: web.Request) -> None:
    if not request.app[SETTINGS_KEY].goals_enabled():
        raise web.HTTPForbidden(text=json.dumps({"error": "Goals are turned off."}), content_type="application/json")


def _goal_error(exc: Exception) -> web.Response | None:
    if isinstance(exc, GoalNotFoundError):
        return web.json_response({"error": str(exc.args[0]) if exc.args else "Goal not found."}, status=404)
    if isinstance(exc, (GoalConflictError, GoalStateError)):
        return web.json_response({"error": str(exc)}, status=409)
    if isinstance(exc, ValidationError):
        message = str(exc.errors()[0].get("msg", exc)).removeprefix("Value error, ")
        return web.json_response({"error": message}, status=400)
    if isinstance(exc, ValueError):
        return web.json_response({"error": str(exc)}, status=400)
    return None


def _goal_route(handler: Handler) -> Handler:
    """Check that Goals is on and map goal errors to HTTP responses."""
    @wraps(handler)
    async def wrapped(request: web.Request) -> web.StreamResponse:
        _require_enabled(request)
        try:
            return await handler(request)
        except Exception as exc:
            response = _goal_error(exc)
            if response is None:
                raise
            return response
    return wrapped


async def _body(request: web.Request) -> str:
    text = await request.text()
    _require_enabled(request)
    return text


def _conversation_id(request: web.Request) -> str:
    value = request.match_info["conversation_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("Invalid conversation ID")
    return value


def _snapshot(request: web.Request, conversation_id: str, *, status: int = 200) -> web.Response:
    goals = request.app[GOAL_STORE_KEY].history(conversation_id)
    goal = goals[0] if goals else None
    return web.json_response({
        "goal": goal.model_dump(mode="json") if goal is not None else None,
        "earlier_goals": [item.model_dump(mode="json", include={"id", "objective", "next", "created_at"})
                          for item in goals[1:]],
    }, status=status)


@_goal_route
async def get_goal_handler(request: web.Request) -> web.Response:
    """Read a conversation's goal and its earlier goals."""
    return _snapshot(request, _conversation_id(request))


@_goal_route
async def goal_history_handler(request: web.Request) -> web.Response:
    """Load one page of a specific goal's journal, scoped to this conversation."""
    conversation_id = _conversation_id(request)
    store = request.app[GOAL_STORE_KEY]
    goal = store.get(request.query.get("goal_id", ""))
    if goal is None or goal.conversation_id != conversation_id:
        raise GoalNotFoundError("Goal not found in this conversation.")
    cursor = request.query.get("before")
    return web.json_response(store.read_history(goal.id, request.query.get("q", ""), int(cursor) if cursor else None))


@_goal_route
async def assign_goal_handler(request: web.Request) -> web.Response:
    """Assign a goal and queue its first turn in this conversation."""
    conversation_id = _conversation_id(request)
    payload = GoalAssignment.model_validate_json(await _body(request))
    request.app[GOAL_CONTROLS_KEY].assign(conversation_id, payload.objective, payload.profile_id)
    return _snapshot(request, conversation_id, status=201)


@_goal_route
async def edit_goal_handler(request: web.Request) -> web.Response:
    """Revise a goal without overwriting concurrent changes."""
    conversation_id = _conversation_id(request)
    payload = GoalEdit.model_validate_json(await _body(request))
    fields = payload.model_dump(exclude_unset=True, exclude={"expected_revision"})
    request.app[GOAL_CONTROLS_KEY].edit(
        conversation_id, payload.expected_revision,
        objective=payload.objective if "objective" in fields else None,
        plan=payload.plan if "plan" in fields else None,
    )
    return _snapshot(request, conversation_id)


@_goal_route
async def control_goal_handler(request: web.Request) -> web.Response:
    """Pause, resume, run now, or cancel the conversation's current goal."""
    conversation_id = _conversation_id(request)
    action = request.match_info["action"]
    payload = GoalControl.model_validate_json((await _body(request)) or "{}")
    controls = request.app[GOAL_CONTROLS_KEY]
    if action == "resume":
        controls.resume(conversation_id, payload.goal_id, payload.profile_id)
    elif action == "run":
        controls.run(conversation_id, payload.goal_id, payload.profile_id)
    elif action == "pause":
        controls.pause(conversation_id, payload.goal_id)
    else:
        controls.cancel(conversation_id, payload.goal_id)
    return _snapshot(request, conversation_id)


@_goal_route
async def reopen_goal_handler(request: web.Request) -> web.Response:
    """Reopen the chat's ended goal and send what still needs doing as the user's message."""
    conversation_id = _conversation_id(request)
    payload = GoalReopen.model_validate_json(await _body(request))
    await request.app[GOAL_CONTROLS_KEY].reopen(conversation_id, payload.goal_id, payload.text, payload.profile_id)
    return _snapshot(request, conversation_id)


@_goal_route
async def answer_goal_handler(request: web.Request) -> web.StreamResponse:
    """Send answers to the goal's questions as the user's message.

    The answers are saved on the goal when the agent receives the message.
    """
    conversation_id = _conversation_id(request)
    payload = GoalAnswers.model_validate_json(await _body(request))
    store = request.app[GOAL_STORE_KEY]
    submission = GoalAnswerSubmission(goal_id=payload.goal_id, answers=payload.answers)
    accepted = store.check_answers(conversation_id, submission)
    message, context, model_text = answer_message(payload.goal_id, accepted)
    return await send_and_reply(request, AgentRunRequest(
        conversation_id=conversation_id, message=message, attachments=None,
        profile_id=payload.profile_id or _saved_profile(request, conversation_id), context=context,
        model_text=model_text,
    ))


def register_goal_routes(app: web.Application) -> None:
    """Register experimental goal assignment, editing, and controls."""
    base = "/api/conversations/sessions/{conversation_id}/goal"
    app.router.add_get(base, get_goal_handler)
    app.router.add_get(base + "/history", goal_history_handler)
    app.router.add_post(base, assign_goal_handler)
    app.router.add_patch(base, edit_goal_handler)
    app.router.add_post(base + "/reopen", reopen_goal_handler)
    app.router.add_post(base + "/answers", answer_goal_handler)
    app.router.add_post(base + "/{action:pause|resume|run|cancel}", control_goal_handler)
