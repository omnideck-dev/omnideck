"""E2E test for agent card status dot colors.

Driven by the fake LLM (MOCK_LLM): real sub-agents reach genuine
success / error / running states, so the cards' status dots reflect
actual agent-lifecycle events — no canned event shapes to drift from
the backend.

  - error:   a sub-agent runs a FAIL directive → raises → status "error".
  - success: a sub-agent replies and completes → status "success".
  - running: a sub-agent runs a slow command (sleep) and is observed
             mid-execution → status "running", then "complete".
"""

import re

import pytest
from playwright.sync_api import Page, expect

from tests.e2e._helpers import HeldCommand
from tests.e2e._protocol import bash, fail, say, spawn
from tests.e2e.pages import ChatView, NetworkView


def test_error_agent_shows_error_dot(page: Page):
    """A failed sub-agent card displays the 'error' status dot.

    The sub raises; spawn_agent views that to the root as an error
    tool-result, so the root still completes — only the sub is errored.
    """
    chat = ChatView(page).goto().new_conversation()
    chat.send(
        spawn(fail("boom"), name="failing_agent")
    ).wait_streaming()

    network = NetworkView(page)
    network.open()
    expect(network.agent_cards.first).to_be_visible(timeout=5000)

    fail_card = network.card_by_name("Failing Agent")
    dot_class = fail_card.status_dot.get_attribute("class") or ""
    assert "error" in dot_class, f"Expected 'error' in class, got: {dot_class}"


def test_success_agent_shows_complete_dot(page: Page):
    """A successful sub-agent card displays the 'complete' status dot."""
    chat = ChatView(page).goto().new_conversation()
    chat.send(
        spawn(say("done"), name="successful_agent")
    ).wait_streaming()

    network = NetworkView(page)
    network.open()
    expect(network.agent_cards.first).to_be_visible(timeout=5000)

    ok_card = network.card_by_name("Successful Agent")
    dot_class = ok_card.status_dot.get_attribute("class") or ""
    assert "complete" in dot_class, f"Expected 'complete' in class, got: {dot_class}"


def test_running_agent_shows_running_dot(page: Page):
    """An in-progress sub-agent shows the 'running' dot, then 'complete'.

    The sub runs a slow bash command, so it's genuinely mid-execution
    when we inspect the card; after it finishes the dot transitions.
    """
    chat = ChatView(page).goto().new_conversation()
    held = HeldCommand()
    chat.send(spawn(held.directive(), name="working_agent"))

    network = NetworkView(page)
    expect(network.indicator).to_be_visible(timeout=30_000)
    network.open()
    expect(network.agent_cards.first).to_be_visible(timeout=5000)

    working_card = network.card_by_name("Working Agent")
    dot = working_card.status_dot
    dot_class = dot.get_attribute("class") or ""
    assert "running" in dot_class, f"Expected 'running' in class, got: {dot_class}"
    held.release()

    expect(dot).to_have_class(re.compile(r"complete"), timeout=15_000)
