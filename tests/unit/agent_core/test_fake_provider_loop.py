"""Integration test: the real AgentExecutor.execute loop driven by the real FakeProvider.

Proves a directive prompt flows through the agent loop end-to-end — the fake
emits a tool call, the loop executes the (stub) tool, then the fake returns
the final reply — using the same code path the app uses.
"""

import pytest
from tests.no_skills import no_skills
from tests.unit.agent_core._execution_inputs import execution_inputs, fake_provider

from agent_core import Agent, AgentCapabilities, AgentExecutor
from conversations import ConversationHistory
from tests.e2e._protocol import bash, say


def _agent() -> Agent:
    return Agent(
        name="fake-agent",
        description="test",
        instruction="You are a test agent.",
        provider="fake",
        model="fake-model",
        options={},

        think=False,
        max_iterations=0,
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_directive_drives_tool_then_reply():
    calls: list[str] = []

    async def run_bash_cmd(cmd: str) -> str:
        """Stub bash tool that records the command."""
        calls.append(cmd)
        return f"RAN:{cmd}"

    history = ConversationHistory([
        {"role": "system", "content": "sys"},
        {"role": "user", "content": bash('echo "hi"') + say("finished")},
    ])

    inputs = execution_inputs(fake_provider(), 1, capabilities=AgentCapabilities(base_tools=[run_bash_cmd], skill_resolver=no_skills))
    execution = await AgentExecutor().execute(history=history, hooks=[], agent=_agent(), **inputs)
    execution.raise_for_status()
    result = execution.output

    # The fake emitted run_bash_cmd, the loop executed it, then the fake
    # returned the SAY reply.
    assert calls == ['echo "hi"']
    assert result == "finished"
    # History contains the tool result the loop recorded.
    assert any(m.get("role") == "tool" and m.get("tool_name") == "run_bash_cmd"
               for m in history.messages)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_plain_prompt_without_directives_echoes():
    history = ConversationHistory([
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hello world"},
    ])

    inputs = execution_inputs(fake_provider(), 1, capabilities=AgentCapabilities(base_tools=[], skill_resolver=no_skills))
    execution = await AgentExecutor().execute(history=history, hooks=[], agent=_agent(), **inputs)
    execution.raise_for_status()
    result = execution.output

    assert result == "hello world"
