"""Tests for the deterministic FakeClient directive protocol."""

import pytest

from tests.unit.agent_core._execution_inputs import fake_client
from providers import ChatResponse, FakeClient
from tests.e2e._protocol import bash, call_tool, open_url, say, send_file, write_file

pytestmark = pytest.mark.unit


async def _run(provider, messages, tools=None):
    """Collect (content_text, tool_calls) from a chat_stream call."""
    deltas = []
    final = None
    async for chunk in provider.chat_stream(model="m", messages=messages, tools=tools):
        if isinstance(chunk, ChatResponse):
            final = chunk
        else:
            deltas.append(chunk)
    assert final is not None
    streamed = "".join(d.content or "" for d in deltas)
    return final, streamed


def _user(text):
    return [{"role": "system", "content": "sys"}, {"role": "user", "content": text}]


def _named(name):
    """A throwaway callable with a given __name__ (stands in for a loaded tool)."""
    def f():  # pragma: no cover - never called
        ...
    f.__name__ = name
    return f


# Tools available "as if" the coder/browser skills were already loaded.
_CODER = [_named("run_bash_cmd"), _named("write_file"), _named("send_file")]
_BROWSER = [_named("new_tab")]
_PLANNING = [_named("commit_routine")]


def _tool_result(messages, tool_name, content="ok"):
    """Append an assistant tool-call turn + its result to the history."""
    return [
        *messages,
        {"role": "assistant", "content": None, "tool_calls": [{"id": "x"}]},
        {"role": "tool", "tool_name": tool_name, "tool_call_id": "x", "content": content},
    ]


@pytest.mark.asyncio
async def test_say_returns_text_no_tools():
    final, streamed = await _run(fake_client(), _user("<<SAY>>hello there<<END>>"))
    assert final.message.content == "hello there"
    assert final.message.tool_calls is None
    assert streamed == "hello there"


@pytest.mark.asyncio
async def test_multiline_say_preserved():
    md = "```python\ndef hello():\n    return 'world'\n```"
    final, _ = await _run(fake_client(), _user(f"<<SAY>>{md}<<END>>"))
    assert final.message.content == md


@pytest.mark.asyncio
async def test_no_directive_echoes_prompt():
    final, _ = await _run(fake_client(), _user("just some text"))
    assert final.message.content == "just some text"


@pytest.mark.asyncio
async def test_bash_loads_coder_skill_when_unavailable():
    """With no coder tools loaded, the fake loads the skill first."""
    final, _ = await _run(fake_client(), _user(bash('echo "hi"')))
    call = final.message.tool_calls[0]
    assert call.function.name == "load_skill"
    assert call.function.arguments == {"name": "coder"}


@pytest.mark.asyncio
async def test_emits_bash_once_skill_loaded():
    final, _ = await _run(
        fake_client(), _user(bash('echo "hi"')), tools=_CODER
    )
    call = final.message.tool_calls[0]
    assert call.function.name == "run_bash_cmd"
    assert call.function.arguments == {"cmd": 'echo "hi"'}
    assert final.done_reason == "tool_calls"


@pytest.mark.asyncio
async def test_bash_after_tool_result_finishes():
    msgs = _tool_result(_user(bash('echo "hi"')), "run_bash_cmd")
    final, _ = await _run(fake_client(), msgs, tools=_CODER)
    assert final.message.tool_calls is None
    assert final.message.content == "done"


@pytest.mark.asyncio
async def test_load_skill_result_does_not_advance_directive():
    """A load_skill result isn't a logical step — bash still comes next."""
    msgs = _tool_result(_user(bash('echo "hi"')), "load_skill")
    final, _ = await _run(fake_client(), msgs, tools=_CODER)
    assert final.message.tool_calls[0].function.name == "run_bash_cmd"


@pytest.mark.asyncio
async def test_loads_routine_planner_before_commit():
    prompt = call_tool(
        "commit_routine",
        draft={"description": "Daily report", "tasks": []},
    )

    final, _ = await _run(fake_client(), _user(prompt))

    call = final.message.tool_calls[0]
    assert call.function.name == "load_skill"
    assert call.function.arguments == {"name": "routine_planner"}


@pytest.mark.asyncio
async def test_nested_task_directives_survive_commit_arguments():
    instruction = write_file("report.txt", "proof") + say("complete")
    draft = {
        "description": "Daily report",
        "tasks": [{"instruction": instruction}],
    }
    prompt = call_tool("commit_routine", draft=draft)

    final, _ = await _run(fake_client(), _user(prompt), tools=_PLANNING)

    call = final.message.tool_calls[0]
    assert call.function.name == "commit_routine"
    assert call.function.arguments["draft"]["tasks"][0]["instruction"] == instruction


_WRITE_THEN_SEND_PROMPT = write_file("notes.txt", "hello") + send_file("notes.txt") + say("sent")


@pytest.mark.asyncio
async def test_write_then_send_step1_write():
    final, _ = await _run(fake_client(), _user(_WRITE_THEN_SEND_PROMPT), tools=_CODER)
    call = final.message.tool_calls[0]
    assert call.function.name == "write_file"
    assert call.function.arguments == {"path": "notes.txt", "content": "hello"}


@pytest.mark.asyncio
async def test_write_then_send_step2_send_after_write():
    msgs = _tool_result(_user(_WRITE_THEN_SEND_PROMPT), "write_file")
    final, _ = await _run(fake_client(), msgs, tools=_CODER)
    call = final.message.tool_calls[0]
    assert call.function.name == "send_file"
    assert call.function.arguments == {"path": "notes.txt"}


@pytest.mark.asyncio
async def test_write_then_send_step3_final_say_after_send():
    msgs = _tool_result(_user(_WRITE_THEN_SEND_PROMPT), "write_file")
    msgs = _tool_result(msgs, "send_file")
    final, _ = await _run(fake_client(), msgs, tools=_CODER)
    assert final.message.tool_calls is None
    assert final.message.content == "sent"


@pytest.mark.asyncio
async def test_open_url():
    final, _ = await _run(
        fake_client(), _user(open_url("https://example.com")), tools=_BROWSER
    )
    call = final.message.tool_calls[0]
    assert call.function.name == "new_tab"
    assert call.function.arguments == {"url": "https://example.com"}


@pytest.mark.asyncio
async def test_open_loads_browser_skill_when_unavailable():
    final, _ = await _run(
        fake_client(), _user(open_url("https://example.com"))
    )
    call = final.message.tool_calls[0]
    assert call.function.name == "load_skill"
    assert call.function.arguments == {"name": "browser"}


@pytest.mark.asyncio
async def test_spawn_passes_nested_protocol_as_instructions():
    prompt = (
        "<<SPAWN coder>><<SAY>>be brief<<END>><<ENDSPAWN>><<SAY>>done<<END>>"
    )
    final, _ = await _run(fake_client(), _user(prompt))
    call = final.message.tool_calls[0]
    assert call.function.name == "spawn_agent"
    assert call.function.arguments["profile"] == "coder"
    # Body passed through verbatim so the sub-agent runs it.
    assert call.function.arguments["instructions"] == "<<SAY>>be brief<<END>>"
    # No explicit name → defaults to SUBAGENT.
    assert call.function.arguments["agent_name"] == "SUBAGENT"


@pytest.mark.asyncio
async def test_nested_spawn_body_matches_balanced_endspawn():
    # A SPAWN whose body itself contains two sibling SPAWNs: the outer
    # body must capture the full nested block (balanced ENDSPAWN), and
    # the root must issue exactly one spawn_agent (the planner).
    inner = (
        "<<SPAWN code_expert|EXECUTOR>><<SAY>>x<<END>><<ENDSPAWN>>"
        "<<SPAWN code_expert|REVIEWER>><<SAY>>y<<END>><<ENDSPAWN>>"
        "<<SAY>>planned<<END>>"
    )
    prompt = f"<<SPAWN research_agent|PLANNER>>{inner}<<ENDSPAWN>>"
    final, _ = await _run(fake_client(), _user(prompt))
    assert len(final.message.tool_calls) == 1
    call = final.message.tool_calls[0]
    assert call.function.name == "spawn_agent"
    assert call.function.arguments["agent_name"] == "PLANNER"
    # The planner's instructions are the full inner block, so when the
    # planner runs it spawns EXECUTOR and REVIEWER itself.
    assert call.function.arguments["instructions"] == inner


@pytest.mark.asyncio
async def test_spawn_arg_carries_optional_display_name():
    # "profile|NAME" sets the sub-agent's UI name so sibling
    # sub-agents can be distinguished in the network view.
    prompt = (
        "<<SPAWN research_agent|ALPHA>><<SAY>>ok<<END>><<ENDSPAWN>>"
    )
    final, _ = await _run(fake_client(), _user(prompt))
    call = final.message.tool_calls[0]
    assert call.function.arguments["profile"] == "research_agent"
    assert call.function.arguments["agent_name"] == "ALPHA"


@pytest.mark.asyncio
async def test_fail_directive_raises_for_error_status():
    # FAIL makes the agent raise, which AgentExecutor.execute turns into an error
    # status via the agent span. Here we just assert the provider
    # raises with the message.
    import pytest
    with pytest.raises(RuntimeError, match="boom"):
        await _run(fake_client(), _user("<<FAIL>>boom<<END>>"))


@pytest.mark.asyncio
async def test_fail_only_raises_after_preceding_tool_completes():
    # With a BASH before the FAIL, the raise must wait until the bash
    # step has completed. Before that result exists the agent has work
    # to do (here, load the coder skill) and does not raise yet; once
    # the bash result is in history, the FAIL fires.
    import pytest

    def run_bash_cmd():  # named so the planner sees the skill available
        return "ok"

    prompt = bash("echo hi") + "<<FAIL>>then boom<<END>>"
    # No bash result yet → not failing; issues the skill load.
    first, _ = await _run(fake_client(), _user(prompt))
    assert first.message.tool_calls[0].function.name == "load_skill"
    # bash result recorded → now it raises.
    msgs = _tool_result(_user(prompt), "run_bash_cmd")
    with pytest.raises(RuntimeError, match="then boom"):
        await _run(fake_client(), msgs, tools=[run_bash_cmd])


@pytest.mark.asyncio
async def test_consecutive_spawns_emit_in_parallel():
    # Two back-to-back SPAWN directives go out as one response with
    # both spawn_agent calls, mirroring a model that delegates to
    # several agents at once (the UI groups them into one card).
    prompt = (
        "<<SPAWN research_agent|ALPHA>><<SAY>>a<<END>><<ENDSPAWN>>"
        "<<SPAWN code_expert|BRAVO>><<SAY>>b<<END>><<ENDSPAWN>>"
        "<<SAY>>done<<END>>"
    )
    final, _ = await _run(fake_client(), _user(prompt))
    names = [c.function.name for c in final.message.tool_calls]
    assert names == ["spawn_agent", "spawn_agent"]
    agent_names = [c.function.arguments["agent_name"]
                   for c in final.message.tool_calls]
    assert agent_names == ["ALPHA", "BRAVO"]


@pytest.mark.asyncio
async def test_spawn_after_completion_returns_final_say():
    prompt = (
        "<<SPAWN coder>><<SAY>>hi<<END>><<ENDSPAWN>><<SAY>>done<<END>>"
    )
    msgs = _tool_result(_user(prompt), "spawn_agent")
    final, _ = await _run(fake_client(), msgs)
    assert final.message.tool_calls is None
    assert final.message.content == "done"


@pytest.mark.asyncio
async def test_list_models_offline():
    models = await fake_client().list_models()
    names = [m.name for m in models]
    assert any("kimi" in n for n in names)
    assert any("qwen" in n for n in names)


async def test_fake_reports_models_in_the_request_format_of_the_provider_it_replaces():
    anthropic = {m.name: m for m in await FakeClient("anthropic_messages").list_models()}
    openai = {m.name: m for m in await FakeClient("openai_responses").list_models()}

    assert anthropic["kimi-k2.5:cloud"].request_format == "anthropic_messages"
    assert anthropic["kimi-k2.5:cloud"].thinking_control == "thinking_budget"
    assert anthropic["kimi-k2.5:cloud"].thinking_excluded_controls == ["temperature", "top_k", "top_p"]
    assert openai["kimi-k2.5:cloud"].request_format == "openai_responses"
    assert openai["kimi-k2.5:cloud"].thinking_excluded_controls == ["temperature", "top_p"]
