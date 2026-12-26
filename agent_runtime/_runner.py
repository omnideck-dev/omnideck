"""Prepare and execute root and child agents inside an application RunSession."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from contextlib import AsyncExitStack
from functools import partial
from pathlib import Path
from uuid import uuid4

from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from agent_core import AgentExecutor, ContextManager, ExecutionContext, ExecutionResult, Hook, ToolLoopError
from agents import AgentProfile
from browser import BrowserRuntime
from conversations import ConversationFiles, ConversationHistory
from events import (
    AgentCompletedPayload,
    AgentEvent,
    AgentStartedPayload,
    ErrorPayload,
    SpawnRequestedPayload,
    StopRequestedError,
    UserAttachment,
    UserMessagePayload,
)
from settings import SettingsReader
from tools import receive_attachment

from ._budget_guard import BudgetGuard
from ._compaction import LLMCompactionStrategy
from ._factory import AgentFactory, profile_agent_name
from ._logging_hook import LoggingHook
from ._loop_detector import LoopDetector
from ._models import AgentRunRequest, RunAttachment, RunPolicy
from ._result_cap import ToolResultCapHook
from ._run_events import ChildEvents
from ._scratchpad_hook import ScratchpadHook
from ._session import RunSession
from ._spawn import make_spawn_tool

logger = logging.getLogger(__name__)
_console = Console(stderr=True)
_CHILD_POLICY = RunPolicy(restore_skills=False, persist_skills=False, include_memory=False)


class AgentRunner:
    """Execute one agent; the supplied session owns the surrounding run."""

    def __init__(
        self,
        *,
        factory: AgentFactory,
        conversation_files: ConversationFiles,
        settings: SettingsReader,
        browser_runtime: BrowserRuntime,
        container_home: Path,
        max_parallel_tools: int,
        spill_dir: Path,
        subagent_idle_timeout: float,
    ) -> None:
        self._factory = factory
        self._files = conversation_files
        self._settings = settings
        self._browser = browser_runtime
        self._container_home = container_home
        self._max_parallel_tools = max_parallel_tools
        self._spill_dir = spill_dir
        self._subagent_idle_timeout = subagent_idle_timeout

    async def run(self, request: AgentRunRequest, session: RunSession) -> ExecutionResult:
        """Translate accepted root input into the shared execution path."""
        try:
            session.root_context.control.check_stop()
            profile = session.profile
            _log_turn_start(profile)
            instruction = request.message
            attachments: list[UserAttachment] = []
            if request.attachments:
                instruction, attachments = _augment_message_with_attachments(
                    request.message, request.attachments, self._container_home,
                )
            self._files.save_conversation_profile(request.conversation_id, profile.id)
            return await self._execute(
                session=session,
                context=session.root_context,
                history=session.history,
                profile=profile,
                message=request.message,
                instruction=instruction,
                attachments=attachments,
                policy=request.policy,
            )
        except StopRequestedError:
            return ExecutionResult("stopped")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Failed to prepare root agent for '%s'", request.conversation_id)
            session.events.add_event(
                AgentEvent(
                    payload=ErrorPayload(
                        type="error",
                        message="An error occurred while processing your message.",
                    )
                )
            )
            return ExecutionResult("error", error=str(exc))

    async def _execute(
        self,
        *,
        session: RunSession,
        context: ExecutionContext,
        history: ConversationHistory | None,
        profile: AgentProfile,
        message: str,
        instruction: str | None = None,
        attachments: list[UserAttachment] | None = None,
        policy: RunPolicy = _CHILD_POLICY,
        correlation_id: str | None = None,
    ) -> ExecutionResult:
        """Use explicit session-owned identity, controls, history, and event delivery."""
        prepared = None
        cancelled = False
        watchdog = None
        started = False
        result = ExecutionResult("error", error="Execution did not complete")
        try:
            context.control.check_stop()
            async with AsyncExitStack() as execution_resources:
                if context.parent is not None and isinstance(context.parent.event_sink, ChildEvents):
                    execution_resources.enter_context(context.parent.event_sink.wait_for_child())
                if isinstance(context.event_sink, ChildEvents):
                    watchdog = await execution_resources.enter_async_context(
                        context.event_sink.watch(self._subagent_idle_timeout)
                    )
                spawn_agent = make_spawn_tool(partial(self._invoke_child, session, context))
                prepared = await self._factory.prepare(
                    profile,
                    spawn_agent=spawn_agent,
                    name=context.agent_name,
                    restored_skill_ids=self._files.load_loaded_skills(session.conversation_id) if policy.restore_skills else (),
                    include_memory=policy.include_memory,
                    connections=session.integration_connections,
                )
                agent = prepared.agent
                if history is None or session.conversation is None:
                    raise RuntimeError("RunSession has no prepared history")
                history.set_system_message(prepared.system_prompt)
                max_iterations = profile.max_iterations or 0
                context_window = profile.context_window or 0
                compaction_threshold = profile.compaction_threshold or 0.75
                hooks: list[Hook] = []
                if max_iterations > 0:
                    hooks.append(BudgetGuard(max_iterations, context.publish))
                hooks += [
                    LoopDetector(context.publish),
                    LoggingHook(agent),
                    ToolResultCapHook(context_window, self._spill_dir),
                    ContextManager(
                        history=history,
                        agent_capabilities=prepared.capabilities,
                        context_limit=context_window,
                        agent_name=agent.name,
                        compaction_threshold=compaction_threshold,
                        max_iterations=max_iterations,
                        publish=context.publish,
                        strategies=[LLMCompactionStrategy(
                            threshold=compaction_threshold, get_provider=self._factory.provider,
                            settings=self._settings, publish=context.publish,
                        )],
                    ),
                    ScratchpadHook(),
                ]
                is_root = context.parent is None
                parent_id = context.parent.execution_id if context.parent is not None else None
                if is_root:
                    for additions in session.additions:
                        for skill in additions.skills:
                            prepared.capabilities.add(skill)
                context.publish(AgentEvent(payload=AgentStartedPayload(
                    type="agent_started", agent_id=context.execution_id, agent_name=context.agent_name,
                    parent_agent_id=parent_id,
                    instruction=instruction if instruction is not None else message,
                    profile_name=profile.name, correlation_id=correlation_id,
                )))
                started = True
                await execution_resources.enter_async_context(self._browser.execution(
                    conversation_id=context.conversation_id,
                    execution_id=context.execution_id,
                    parent_execution_id=parent_id,
                    execution_resources=execution_resources,
                    conversation_resources=session.conversation.resources,
                    agent_profile_id=profile.id,
                    browser_profile_id=profile.browser_profile_id,
                ))
                if is_root:
                    for additions in session.additions:
                        for event in additions.opening_events:
                            context.publish(event)
                if not is_root or session.request.trigger is None:
                    context.publish(
                        AgentEvent(
                            payload=UserMessagePayload(
                                type="user_message", content=message, attachments=attachments or [],
                                context=list(session.request.context) if is_root else [],
                            ),
                            model_text=session.request.model_text if is_root else None,
                        )
                    )
                result = await AgentExecutor().execute(
                    history=history,
                    agent=agent,
                    capabilities=prepared.capabilities,
                    provider=prepared.provider,
                    context=context,
                    max_parallel_tools=self._max_parallel_tools,
                    hooks=hooks,
                )
                result.raise_for_status()
        except asyncio.CancelledError:
            cancelled = True
            result = ExecutionResult("stopped")
            raise
        except StopRequestedError:
            if result.status != "stopped":
                result = ExecutionResult("stopped")
        except ToolLoopError as exc:
            if result.status != "error" or result.error == "Execution did not complete":
                result = ExecutionResult("error", error=str(exc))
        except Exception as exc:
            if watchdog is None or not watchdog.expired() or not isinstance(exc, TimeoutError):
                result = ExecutionResult("error", error=str(exc))
                raise
            if context.control.stop_event.is_set():
                result = ExecutionResult("stopped")
            else:
                result = ExecutionResult(
                    "error", error=f"Sub-agent {context.agent_name} made no progress for {self._subagent_idle_timeout:g} seconds",
                )
        finally:
            if started:
                context.publish(AgentEvent(payload=AgentCompletedPayload(
                    type="agent_completed", agent_id=context.execution_id, agent_name=context.agent_name,
                    status=result.status,
                )))
            session.executions.finish(context)
            if (
                policy.persist_skills
                and not cancelled
                and prepared is not None
                and prepared.capabilities.loaded_skill_ids
            ):
                try:
                    self._files.save_loaded_skills(session.conversation_id, prepared.capabilities.loaded_skill_ids)
                except Exception:
                    logger.exception("Failed to save loaded skills for '%s'", session.conversation_id)
        return result

    async def _invoke_child(
        self,
        session: RunSession,
        parent: ExecutionContext,
        instructions: str,
        profile: str,
        agent_name: str,
    ) -> str:
        session.executions.require_parent(parent)
        parent.control.check_stop()
        agent_profile = self._factory.profiles.get(profile)
        if agent_profile is None:
            return f"Agent profile '{profile}' not found. Call list_agent_profiles() to see available profiles."
        if not agent_profile.enabled:
            return f"Agent profile '{profile}' is disabled and cannot be used by spawn_agent. Call list_agent_profiles() to see available profiles."
        child, history = session.executions.create_child(parent, agent_name or profile_agent_name(agent_profile))
        correlation_id = uuid4().hex
        parent.publish(AgentEvent(payload=SpawnRequestedPayload(type="spawn_requested", correlation_id=correlation_id)))
        result = await self._execute(
            session=session,
            context=child,
            history=history,
            profile=agent_profile,
            message=instructions,
            correlation_id=correlation_id,
        )
        result.raise_for_status()
        return (result.output or "").strip()


def _augment_message_with_attachments(
    message: str,
    run_attachments: Sequence[RunAttachment],
    container_home: Path,
) -> tuple[str, list[UserAttachment]]:
    """Write attachments and return model text plus structured event metadata."""
    file_lines = []
    attachments: list[UserAttachment] = []
    for item in run_attachments:
        container_path = receive_attachment(
            base64_encoded=item.base64_encoded,
            content_type=item.content_type,
            filename=item.filename,
            home_dir=container_home,
        )
        name = item.filename or "unnamed"
        file_lines.append(f"  - {name} ({item.content_type}) -> {container_path}")
        attachments.append(
            UserAttachment(
                filename=name,
                content_type=item.content_type,
                path=container_path,
            )
        )

    files_block = "\n".join(file_lines)
    augmented = f"{message}\n\n[Attached files written to virtual computer]\n{files_block}"
    return augmented, attachments


def _log_turn_start(profile: AgentProfile) -> None:
    """Print a Rich panel showing the active profile and its settings."""
    body = Text()
    body.append("profile: ", style="bold")
    body.append(profile.name, style="bright_magenta")
    body.append(f" ({profile.id})", style="dim")
    body.append("\nmodel:   ", style="bold")
    body.append(profile.model or "—", style="bright_yellow")
    if profile.skills:
        body.append("\nskills:  ", style="bold")
        body.append(", ".join(profile.skills), style="bright_cyan")
    params = []
    if profile.temperature is not None:
        params.append(f"temp={profile.temperature}")
    if profile.top_k is not None:
        params.append(f"top_k={profile.top_k}")
    if profile.top_p is not None:
        params.append(f"top_p={profile.top_p}")
    if profile.repeat_penalty is not None:
        params.append(f"repeat_penalty={profile.repeat_penalty}")
    if profile.num_predict is not None:
        params.append(f"num_predict={profile.num_predict}")
    if profile.context_window is not None:
        params.append(f"ctx={profile.context_window}")
    if profile.compaction_threshold is not None:
        params.append(f"compact@{int(profile.compaction_threshold * 100)}%")
    if profile.think:
        params.append("think")
    if profile.reasoning_effort is not None:
        params.append(f"reasoning_effort={profile.reasoning_effort}")
    if profile.reasoning_summary is not None:
        params.append(f"reasoning_summary={profile.reasoning_summary}")
    if profile.thinking_budget is not None:
        params.append(f"thinking_budget={profile.thinking_budget}")
    if profile.max_iterations is not None:
        params.append(f"max_iter={profile.max_iterations}")
    if params:
        body.append("\nparams:  ", style="bold")
        body.append(", ".join(params), style="dim")

    _console.print(
        Panel(
            body,
            title="[bold bright_magenta]🤖 Agent Turn[/bold bright_magenta]",
            border_style="bright_magenta",
            expand=False,
        )
    )


__all__ = ["AgentRunner"]
