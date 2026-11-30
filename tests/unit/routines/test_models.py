"""Routine, task and run models."""

import pytest

from routines import Routine, Run, Task, TaskResult

pytestmark = pytest.mark.unit


def test_routine_defaults():
    """Routine gets an ID and created_at automatically."""
    g = Routine(description="test routine")
    assert g.id
    assert g.created_at
    assert g.status == "active"
    assert g.cron is None


def test_routine_with_cron():
    """Routine with cron expression."""
    g = Routine(description="recurring", cron="0 */2 * * *")
    assert g.cron == "0 */2 * * *"


def test_task_defaults():
    """Task gets sensible defaults."""
    t = Task(routine_id="g1", description="do thing", instruction="prompt")
    assert t.agent_profile is None
    assert t.depends_on == []
    assert t.max_retries == 3


def test_task_with_deps():
    """Task with dependencies."""
    t = Task(
        routine_id="g1", description="step 2", instruction="prompt",
        depends_on=["t1", "t2"],
    )
    assert t.depends_on == ["t1", "t2"]


def test_run_defaults():
    """Run starts as pending."""
    r = Run(routine_id="g1")
    assert r.status == "pending"
    assert r.started_at is None
    assert r.completed_at is None


def test_task_result_defaults():
    """TaskResult starts as pending with zero retries."""
    tr = TaskResult(run_id="r1", task_id="t1")
    assert tr.status == "pending"
    assert tr.retry_count == 0
    assert tr.result is None


def test_model_dump_roundtrip():
    """Models can be serialized and deserialized."""
    g = Routine(description="test")
    data = g.model_dump()
    g2 = Routine(**data)
    assert g2.id == g.id
    assert g2.description == g.description
