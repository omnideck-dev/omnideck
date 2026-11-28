"""Tests for BudgetGuard hook."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from events import UserMessagePayload
from agent_core import BudgetGuard


class _FakeHistory:
    """Stand-in for ConversationHistory — hooks read but never write to it."""


@pytest.fixture
def published_spy():
    """Capture published events so tests can inspect the emitted nudge."""
    return MagicMock()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_no_action_within_budget(published_spy):
    guard = BudgetGuard(5, published_spy)
    await guard.before_model(_FakeHistory(), 3, "TEST")
    assert published_spy.call_count == 0


@pytest.mark.unit
@pytest.mark.asyncio
async def test_triggers_at_limit(published_spy):
    guard = BudgetGuard(3, published_spy)
    await guard.before_model(_FakeHistory(), 4, "TEST")
    assert published_spy.call_count == 1
    payload = published_spy.call_args[0][0].payload
    assert isinstance(payload, UserMessagePayload)
    assert "budget exhausted" in payload.content.lower()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_only_triggers_once(published_spy):
    guard = BudgetGuard(2, published_spy)
    await guard.before_model(_FakeHistory(), 3, "TEST")
    await guard.before_model(_FakeHistory(), 4, "TEST")
    assert published_spy.call_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_disabled_when_zero(published_spy):
    guard = BudgetGuard(0, published_spy)
    await guard.before_model(_FakeHistory(), 100, "TEST")
    assert published_spy.call_count == 0
