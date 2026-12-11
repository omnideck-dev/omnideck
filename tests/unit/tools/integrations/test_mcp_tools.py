import json
from dataclasses import replace
from unittest.mock import AsyncMock

from mcp_protocol import parse_discovered_operations
from integrations import IntegrationConnection
from tools import connection_tools


async def test_connection_bound_tools_keep_schema_and_respect_grants():
    schema = {"type": "object", "properties": {"integration_id": {"type": "string"}}}
    operations = parse_discovered_operations(json.dumps([
        {"id": "mcp.search", "title": "Search", "description": "Find messages", "input_schema": schema},
    ]))
    call = AsyncMock(return_value={"content": []})
    one = IntegrationConnection("one", "mcp", label="Work", discovered_operations=operations)
    assert not connection_tools(one, invoke=call)
    one = replace(one, operation_grants=frozenset({"mcp.search"}))
    two = replace(one, id="two", label="Personal")
    tools = connection_tools(one, invoke=call) + connection_tools(two, invoke=call)
    assert len(tools) == 2 and tools[0].__name__ != tools[1].__name__
    assert all(len(tool.__name__) <= 64 for tool in tools)
    assert tools[0].definition()["function"]["parameters"] == schema
    await tools[1](integration_id="upstream-not-routing")
    call.assert_awaited_once_with("two", "mcp.search", {"integration_id": "upstream-not-routing"})
    assert not connection_tools(replace(one, state="broken"), invoke=call)
