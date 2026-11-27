"""Autonomous task engine — persistent, background-executing routines.

Public API::

    from routines import get_store

    store = get_store()  # lazily initialized on first call
"""

from __future__ import annotations

from routines._file_store import ROUTINES_SUBDIR, FileTaskStore
from routines._notifier import TelegramNotifier
from routines._scheduling import RoutineWorkSource, TaskExecutorProtocol
from routines._service import RoutineService
from routines._singleton import get_store
from routines._store import TaskStore
from routines._tools import add_task, begin_routine, commit_routine, list_routines, list_tasks, trigger_routine
from ._models import Routine, Run, Task, TaskResult

__all__ = [
    "FileTaskStore",
    "ROUTINES_SUBDIR",
    "Routine",
    "RoutineService",
    "RoutineWorkSource",
    "Run",
    "Task",
    "TaskExecutorProtocol",
    "TaskResult",
    "TaskStore",
    "TelegramNotifier",
    "add_task",
    "begin_routine",
    "commit_routine",
    "get_store",
    "list_routines",
    "list_tasks",
    "trigger_routine",
]
