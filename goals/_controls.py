"""The user's goal actions, checked against the chat's state before they change a goal."""

from __future__ import annotations

from collections.abc import Callable

from agents import AgentProfile, ProfileLookup
from agent_runtime import AgentRunRequest, AgentRuntime, RunConflictError
from conversations import ConversationFiles

from ._models import Goal, GoalStep
from ._store import GoalConflictError, GoalNotFoundError, GoalStateError, GoalStore


class GoalControls:
    """Assign, edit, pause, resume, run, cancel, reopen and stop goals for the user.

    Args:
        store: Where goals are saved.
        runtime: Runs and stops the chats' agents.
        conversations: Each chat's saved agent and title.
        profiles: The agent profiles a goal may run with.
        default_agent: Returns the id of the agent the user picked as the default.
    """

    def __init__(
        self, store: GoalStore, runtime: AgentRuntime, conversations: ConversationFiles, profiles: ProfileLookup,
        default_agent: Callable[[], str],
    ) -> None:
        self._store = store
        self._runtime = runtime
        self._conversations = conversations
        self._profiles = profiles
        self._default_agent = default_agent

    def assign(self, conversation_id: str, objective: str, profile_id: str | None) -> Goal:
        """Give a chat a new goal, unless it already has an unfinished one."""
        if self._store.current(conversation_id) is not None:
            raise GoalConflictError("This conversation already has an unfinished goal")
        profile = self._usable_profile(profile_id or self._saved_profile(conversation_id))
        if profile is None:
            raise ValueError("Choose an enabled agent with a configured model.")
        Goal(conversation_id=conversation_id, objective=objective)
        self._conversations.ensure_conversation(conversation_id, title=objective.strip(), profile_id=profile.id)
        return self._store.create(conversation_id, objective)

    def edit(
        self, conversation_id: str, expected_revision: int, *, objective: str | None, plan: list[GoalStep] | None,
    ) -> Goal:
        """Change the goal's text or its steps' text. Step progress stays as the agent saved it."""
        goal = self._store.current(conversation_id)
        if goal is None:
            raise GoalNotFoundError("No unfinished goal in this conversation.")
        return self._store.update(
            goal.id, expected_revision, actor="user", objective=objective,
            plan=_user_plan(goal.plan, plan) if plan is not None else None,
        )

    def pause(self, conversation_id: str, goal_id: str | None) -> Goal:
        """Pause the goal and stop the chat's running agent."""
        goal = self._open_goal(conversation_id, goal_id)
        paused = self._store.pause(goal.id)
        self._stop_chat(conversation_id)
        return paused

    def cancel(self, conversation_id: str, goal_id: str | None) -> Goal:
        """End the goal and stop the chat's running agent."""
        goal = self._open_goal(conversation_id, goal_id)
        cancelled = self._store.cancel(goal.id)
        self._stop_chat(conversation_id)
        return cancelled

    def resume(self, conversation_id: str, goal_id: str | None, profile_id: str | None) -> Goal:
        """Let a paused goal run again with the chat's agent."""
        goal = self._open_goal(conversation_id, goal_id)
        profile = self._run_profile(conversation_id, profile_id)
        resumed = self._store.resume(goal.id)
        self._conversations.save_conversation_profile(conversation_id, profile.id)
        return resumed

    def run(self, conversation_id: str, goal_id: str | None, profile_id: str | None) -> Goal:
        """Run the goal now, unless the chat's agent is still replying."""
        goal = self._open_goal(conversation_id, goal_id)
        profile = self._run_profile(conversation_id, profile_id)
        if self._runtime.active_for_conversation(conversation_id) is not None:
            raise GoalStateError("Wait for the current response to finish before running the goal.")
        started = self._store.run(goal.id)
        self._conversations.save_conversation_profile(conversation_id, profile.id)
        return started

    async def reopen(self, conversation_id: str, goal_id: str | None, text: str, profile_id: str | None) -> Goal:
        """Reopen the chat's ended goal and send what still needs doing as the user's message."""
        goal = self._store.latest(conversation_id)
        if goal is None or not goal.ended:
            raise GoalStateError("This chat has no ended goal to reopen.")
        if goal_id is not None and goal_id != goal.id:
            raise GoalConflictError("This chat has a newer goal. Refresh before reopening.")
        if self._runtime.active_for_conversation(conversation_id) is not None:
            raise GoalStateError("Wait for the current response to finish before reopening.")
        run_profile = profile_id or self._saved_profile(conversation_id)
        self._runtime.resolve_profile(run_profile)
        reopened = self._store.reopen(goal.id)
        try:
            await self._runtime.start(AgentRunRequest(
                conversation_id=conversation_id, message=text, attachments=None, profile_id=run_profile,
            ))
        except RunConflictError:
            raise GoalStateError("Another message is already being processed for this conversation.") from None
        return reopened

    def stop_runs(self) -> None:
        """Stop every goal run and goal chat turn, leaving every goal as it was.

        A stopped wake run keeps its wake and runs again, marked interrupted.
        """
        for goal in self._store.recover_claims():
            self._stop_chat(goal.conversation_id)

    def _open_goal(self, conversation_id: str, goal_id: str | None) -> Goal:
        goal = self._store.current(conversation_id)
        if goal is None:
            if self._store.latest(conversation_id) is not None:
                raise GoalStateError("This goal has ended. Reopen it first.")
            raise GoalNotFoundError("No unfinished goal in this conversation.")
        if goal_id is not None and goal_id != goal.id:
            raise GoalConflictError("This chat has a different goal. Refresh before changing it.")
        return goal

    def _run_profile(self, conversation_id: str, profile_id: str | None) -> AgentProfile:
        profile = self._usable_profile(profile_id or self._saved_profile(conversation_id))
        if profile is None:
            raise ValueError("This chat's agent was deleted or turned off. Choose another agent in the chat.")
        return profile

    def _usable_profile(self, profile_id: str | None) -> AgentProfile | None:
        profile = self._profiles.get(profile_id or self._default_agent())
        if profile is None or not profile.enabled or not profile.model or not profile.provider:
            return None
        return profile

    def _saved_profile(self, conversation_id: str) -> str | None:
        return self._conversations.load_conversation_profile(conversation_id)

    def _stop_chat(self, conversation_id: str) -> None:
        handle = self._runtime.active_for_conversation(conversation_id)
        if handle is not None:
            handle.stop()


def _user_plan(saved: list[GoalStep], edited: list[GoalStep]) -> list[GoalStep]:
    progress = {step.id: step.status for step in saved}
    return [step.model_copy(update={"status": progress.get(step.id, "pending")}) for step in edited]
