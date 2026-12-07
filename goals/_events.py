"""Event payloads for goal changes shown in a conversation."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from events import EventPayload


class GoalWakeupData(BaseModel):
    """A goal run that no user message started.

    Attributes:
        reason: Why the run started: planned, run_now, retry, or interrupted.
        step: Title of the plan step the run works on, or empty when no step is open.
    """

    kind: Literal["wakeup"]
    wake_id: str
    reason: Literal["planned", "run_now", "retry", "interrupted"]
    step: str


class GoalTransitionData(BaseModel):
    """A goal change shown in the conversation timeline.

    Attributes:
        resume_at: The planned run time for a scheduled transition.
        question_count: Open questions the goal waits on, for a waiting transition.
    """

    kind: Literal["scheduled", "waiting", "error", "completed", "edited"]
    resume_at: str | None = None
    question_count: int = 0


class GoalEventPayload(EventPayload):
    """A goal event shared by model context and conversation rendering."""

    type: Literal["goal"]
    goal_id: str
    data: Annotated[GoalWakeupData | GoalTransitionData, Field(discriminator="kind")]
