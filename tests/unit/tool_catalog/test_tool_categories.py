"""Unit tests for the tool-category registry.

``tool_categories()`` returns every tool category with the tools it currently
grants: feature-gated static categories carry a fixed tool set, integration
categories resolve against the connected integrations. These cover which static
categories the flags expose and
integration categories resolving (or staying empty) by connection state.
"""

import inspect
from dataclasses import replace

import pytest

from tool_schemas import SchemaTool, callable_to_json_schema
from agent_runtime import AgentFactory
from agents import AgentProfile
from brokering import OPERATIONS_BY_GROUP
from settings import load_config
from integrations import IntegrationConnection
from settings import save_settings
from tool_catalog import tool_categories

_STATIC_IDS = {
    "coding",
    "browser",
    "webfetch",
    "memory",
    "planning",
    "desktop",
    "custom_tools",
}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    """Default: all flags on, no integrations connected."""
    _set_flags(monkeypatch, desktop=True)
    save_settings({"custom_tools_enabled": True})


def _set_flags(monkeypatch, *, desktop: bool):
    monkeypatch.setenv("ENABLE_DESKTOP", "true" if desktop else "false")
    load_config.cache_clear()


def _connections(*operation_ids):
    return (IntegrationConnection(
        id="acct-1", slug="acct", operation_grants=frozenset(operation_ids),
    ),)


def _names(tools):
    return {t.__name__ for t in tools}


@pytest.mark.unit
async def test_lists_static_and_integration_categories():
    cats = await tool_categories()
    assert _STATIC_IDS <= set(cats)
    assert not any(cid.startswith("integration:") for cid in cats)
    assert "integration:acct-1" in await tool_categories(_connections("email.messages.search"))


@pytest.mark.unit
async def test_each_category_has_metadata():
    for c in (await tool_categories()).values():
        assert c.label, f"{c.id} missing label"
        assert c.description, f"{c.id} missing description"


@pytest.mark.unit
async def test_agent_tools_have_schema_ready_google_docstrings():
    """Require agent-visible descriptions and Google-style argument docs."""
    async def spawn_agent() -> str:
        raise AssertionError("Schema checks must not spawn children")

    every_operation = frozenset().union(*OPERATIONS_BY_GROUP.values())
    connections = (IntegrationConnection(id="acct-1", slug="acct", operation_grants=every_operation),)
    categories = await tool_categories(connections)
    profile = AgentProfile(
        id="all", name="All", tool_categories=list(categories), allow_spawn=True, allow_load_skills=True,
    )
    state = await AgentFactory().build_capabilities(profile, spawn_agent=spawn_agent, connections=connections)
    exposed_tools = [tool for tool in state.tools if tool is not spawn_agent]
    assert any(tool.__name__.startswith("search_email_") for tool in exposed_tools)

    errors: list[str] = []
    for tool in {tool.__name__: tool for tool in exposed_tools}.values():
        signature = inspect.signature(tool)
        missing_types = [
            name for name, parameter in signature.parameters.items()
            if parameter.annotation is inspect.Parameter.empty
        ]
        if missing_types:
            errors.append(f"{tool.__name__}: untyped args: {', '.join(missing_types)}")
        if signature.return_annotation is inspect.Signature.empty:
            errors.append(f"{tool.__name__}: missing return type")
        schema = callable_to_json_schema(tool)["function"]
        if not schema["description"]:
            errors.append(f"{tool.__name__}: missing summary")
        properties = schema["parameters"]["properties"]
        if properties and not isinstance(tool, SchemaTool) and "Args:" not in (inspect.getdoc(tool) or ""):
            errors.append(f"{tool.__name__}: parameters must use a Google-style Args: section")
        missing_args = [name for name, prop in properties.items() if not prop.get("description")]
        if missing_args:
            errors.append(f"{tool.__name__}: undocumented args: {', '.join(missing_args)}")

    assert not errors, "\n".join(errors)


@pytest.mark.unit
async def test_static_category_carries_its_tools():
    coding = (await tool_categories())["coding"]
    assert {"read_file", "run_bash_cmd"} <= _names(coding.tools)


@pytest.mark.unit
async def test_desktop_off_drops_desktop_category(monkeypatch):
    _set_flags(monkeypatch, desktop=False)
    cats = await tool_categories()
    assert "desktop" not in cats
    assert "coding" in cats


@pytest.mark.unit
async def test_custom_tools_follows_runtime_setting():
    """Custom Tools availability changes immediately with its user setting."""
    save_settings({"custom_tools_enabled": False})
    assert "custom_tools" not in await tool_categories()

    save_settings({"custom_tools_enabled": True})
    custom_tools = (await tool_categories())["custom_tools"]
    assert custom_tools.description == "The agent can create, look up, and run reusable tools."


@pytest.mark.unit
async def test_integration_category_empty_when_disconnected():
    connection = replace(_connections("email.messages.search")[0], state="stopped")
    email = (await tool_categories((connection,)))["integration:acct-1"]
    assert email.tools == []


@pytest.mark.unit
async def test_integration_category_resolves_when_connected():
    email = (await tool_categories(_connections("email.messages.search")))["integration:acct-1"]
    names = _names(email.tools)
    assert len(names) == 1
    assert next(iter(names)).startswith("search_email_")
    assert "send_email" not in names  # read tier only


@pytest.mark.unit
async def test_connected_flag_tracks_integration_state():
    cats = await tool_categories()
    assert cats["coding"].connected is None  # static: no connection concept
    connection = replace(_connections("email.messages.search")[0], state="stopped")
    assert (await tool_categories((connection,)))["integration:acct-1"].connected is False
    assert (await tool_categories(_connections("email.messages.search")))["integration:acct-1"].connected is True


@pytest.mark.unit
async def test_static_categories_built_once():
    # Cached for the process under fixed flags: same object each call.
    assert (await tool_categories())["coding"] is (await tool_categories())["coding"]
