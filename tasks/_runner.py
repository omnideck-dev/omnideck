"""Background TaskRunner — asyncio loop that executes tasks autonomously."""

from __future__ import annotations

import asyncio
import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from config import RoutinesConfig
    from tasks._models import Task, TaskResult
    from tasks._notifier import TelegramNotifier
    from tasks._store import TaskStore

logger = logging.getLogger(__name__)


class TaskExecutorProtocol(Protocol):
    """Runs one task step as an agent and reports its output.

    The runner only schedules steps. Starting agents belongs to the layer
    above this package, which supplies the concrete executor.
    """

    async def run(self, task_result: TaskResult, task: Task) -> tuple[str, list[str]]:
        """Execute a task and return its result text and file output paths."""
        ...


class TaskRunner:
    """Background loop that polls for ready tasks and executes them.

    Runs as an asyncio task inside the aiohttp server process. Not a
    separate process — this keeps things simple and lets us reuse the
    existing event loop, providers, and browser contexts.
    """

    def __init__(
        self,
        store: TaskStore,
        executor: TaskExecutorProtocol,
        config: RoutinesConfig,
        notifier: TelegramNotifier | None = None,
    ) -> None:
        self._store = store
        self._executor = executor
        self._config = config
        self._notifier = notifier
        self._running: dict[str, asyncio.Task] = {}  # result_id → asyncio.Task
        self._running_routine_ids: dict[str, str] = {}  # result_id → routine_id
        self._running_run_ids: dict[str, str] = {}  # result_id → run_id
        self._blocked_routine_ids: set[str] = set()
        self._blocked_run_ids: set[str] = set()
        # Serialize overlapping routine/run deletes so cleanup is not cancelled
        # a second time by another deletion of the same execution tree.
        self._execution_control_lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._paused = False
        self._loop_task: asyncio.Task | None = None

    async def start(self) -> None:
        """Start the runner. Called from aiohttp on_startup."""
        self._store.reset_stale_running()
        self._loop_task = asyncio.create_task(self._poll_loop(), name="task-runner-poll")
        logger.info("Task runner started")

    async def stop(self) -> None:
        """Stop the runner. Called from aiohttp on_cleanup."""
        self._stop_event.set()
        if self._loop_task:
            self._loop_task.cancel()
        if self._running:
            logger.info("Waiting for %d running tasks", len(self._running))
            _done, pending = await asyncio.wait(
                self._running.values(),
                timeout=self._config.shutdown_timeout,
            )
            for task in pending:
                # A deletion may already be awaiting TaskExecutor's cleanup.
                # Cancelling again would interrupt that ownership handoff.
                if not task.cancelling():
                    task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    def pause(self) -> None:
        """Pause the runner — stop picking up new tasks."""
        self._paused = True

    def resume(self) -> None:
        """Resume the runner."""
        self._paused = False

    @asynccontextmanager
    async def stop_routine(self, routine_id: str) -> AsyncIterator[None]:
        """Cancel and await owned work; keep admission blocked until the caller exits."""
        async with self._execution_control_lock:
            self._blocked_routine_ids.add(routine_id)
            try:
                await self._cancel_tasks([
                    result_id for result_id, owner in self._running_routine_ids.items() if owner == routine_id
                ])
                yield
            finally:
                self._blocked_routine_ids.discard(routine_id)

    @asynccontextmanager
    async def stop_run(self, run_id: str) -> AsyncIterator[None]:
        """Cancel and await this run's work; block its admission until the caller exits."""
        async with self._execution_control_lock:
            self._blocked_run_ids.add(run_id)
            try:
                await self._cancel_tasks([
                    result_id for result_id, owner in self._running_run_ids.items() if owner == run_id
                ])
                yield
            finally:
                self._blocked_run_ids.discard(run_id)

    async def _cancel_tasks(self, result_ids: list[str]) -> None:
        """Await TaskExecutor's agent-tree cleanup while all storage still exists."""
        executions = [self._running[result_id] for result_id in result_ids if result_id in self._running]
        for execution in executions:
            if not execution.cancelling():
                execution.cancel()
        if executions:
            await asyncio.gather(*executions, return_exceptions=True)
        self._prune_finished()

    def _prune_finished(self) -> None:
        done = [result_id for result_id, execution in self._running.items() if execution.done()]
        for result_id in done:
            del self._running[result_id]
            self._running_routine_ids.pop(result_id, None)
            self._running_run_ids.pop(result_id, None)

    @property
    def status(self) -> dict:
        """Return current runner status for the API."""
        return {
            "running": self._loop_task is not None and not self._loop_task.done()
            and not self._paused and not self._stop_event.is_set(),
            "paused": self._paused,
            "active_tasks": len(self._running),
            "max_concurrent": self._config.max_concurrent,
            "running_routine_ids": list(set(self._running_routine_ids.values())),
        }

    async def _poll_loop(self) -> None:
        """Main loop — poll for work on each tick."""
        while not self._stop_event.is_set():
            if not self._paused:
                try:
                    await self._tick()
                except Exception:
                    logger.exception("Error in runner tick")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(),
                    timeout=self._config.poll_interval,
                )
                break  # stop_event was set
            except asyncio.TimeoutError:
                pass  # Normal — just means the poll interval elapsed

    async def _tick(self) -> None:
        """Single tick: spawn due runs, pick up ready tasks, clean up finished."""
        for routine in self._store.get_due_recurring_routines():
            if routine.id in self._blocked_routine_ids:
                continue
            run = self._store.queue_run(routine.id)
            self._store.stamp_last_run_spawned(routine.id)
            logger.info("Spawned run #%d for routine %s", run.run_number, routine.id)

        for task_result, task in self._store.get_ready_task_results():
            if task.routine_id in self._blocked_routine_ids or task_result.run_id in self._blocked_run_ids:
                continue
            if len(self._running) >= self._config.max_concurrent:
                break
            if task_result.id not in self._running:
                self._store.mark_task_result_running(task_result.id)
                self._store.update_run_status(task_result.run_id)
                self._running[task_result.id] = asyncio.create_task(
                    self._execute(task_result, task),
                    name=f"task-exec-{task_result.id[:8]}",
                )
                self._running_routine_ids[task_result.id] = task.routine_id
                self._running_run_ids[task_result.id] = task_result.run_id

        self._prune_finished()

    async def _execute(self, task_result: "TaskResult", task: "Task") -> None:
        """Execute a task, recording outcome into its result."""
        try:
            result_text, file_paths = await self._executor.run(task_result, task)
            if file_paths:
                self._store.set_file_outputs(task_result.id, file_paths)
            self._store.mark_task_result_completed(task_result.id, result_text)
        except Exception:
            error_msg = traceback.format_exc()
            logger.exception("Task %s failed", task.description)

            if task_result.retry_count < task.max_retries:
                self._store.increment_retry(task_result.id, error_msg)
                self._store.update_task_result_status(task_result.id, "pending")
                logger.info(
                    "Task %s queued for retry (%d/%d)",
                    task.description,
                    task_result.retry_count + 1,
                    task.max_retries,
                )
            else:
                self._store.mark_task_result_failed(task_result.id, error_msg)

        new_status = self._store.update_run_status(task_result.run_id)
        if new_status in ("completed", "failed") and self._notifier:
            await self._notify_run_finished(task_result.run_id, new_status)

    async def _notify_run_finished(self, run_id: str, status: str) -> None:
        """Send a Telegram notification when a run reaches a terminal state."""
        from tasks._notifier import format_run_completed, format_run_failed

        cfg = self._config.notifications
        if status == "completed" and not cfg.on_run_completed:
            return
        if status == "failed" and not cfg.on_run_failed:
            return

        run = self._store.get_run(run_id)
        if not run:
            return
        routine = self._store.get_routine(run.routine_id)
        if not routine:
            return

        results = self._store.get_task_results(run_id)
        tasks = {t.id: t for t in self._store.list_tasks(run.routine_id)}
        completed_count = sum(1 for r in results if r.status == "completed")
        total_count = len(results)

        duration = ""
        if run.started_at and run.completed_at:
            try:
                start = datetime.fromisoformat(run.started_at)
                end = datetime.fromisoformat(run.completed_at)
                secs = int((end - start).total_seconds())
                duration = f"{secs // 60}m {secs % 60}s" if secs >= 60 else f"{secs}s"
            except (ValueError, TypeError):
                duration = ""

        # Collect file outputs from all completed tasks in this run
        all_files: list[Path] = []
        if cfg.include_files:
            for r in results:
                for fp in r.file_outputs:
                    p = Path(fp)
                    if p.is_file():
                        all_files.append(p)

        if status == "completed":
            # Use the last completed task's result as the final output
            last_result = ""
            for r in reversed(results):
                if r.status == "completed" and r.result:
                    last_result = r.result
                    break
            message = format_run_completed(
                routine_description=routine.description,
                run_number=run.run_number,
                duration=duration,
                total_tasks=total_count,
                completed_tasks=completed_count,
                final_output=last_result,
                file_count=len(all_files),
            )
        else:
            # Find the failed task
            failed_desc = "unknown"
            error = ""
            for r in results:
                if r.status == "failed":
                    task = tasks.get(r.task_id)
                    failed_desc = task.description if task else r.task_id
                    error = r.error or ""
                    break
            message = format_run_failed(
                routine_description=routine.description,
                run_number=run.run_number,
                duration=duration,
                total_tasks=total_count,
                completed_tasks=completed_count,
                failed_task_description=failed_desc,
                error=error,
            )

        assert self._notifier is not None  # Guarded by caller
        await self._notifier.send(message, all_files if all_files else None)


__all__ = ["TaskRunner"]
