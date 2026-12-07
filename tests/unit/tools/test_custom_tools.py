"""The custom tool agent tools save into, and run from, the registry they are given."""

import pytest

from tools import CustomToolRegistry, CustomTools


@pytest.mark.unit
async def test_program_tool_is_saved_run_and_announced(tmp_path):
    registry = CustomToolRegistry(tmp_path / "registry.json", tmp_path / "scripts")
    published = []
    tools = CustomTools(registry, publish=published.append)

    created = await tools.create_custom_tool(
        name="greet", description="Say hello", tool_type="program", language="bash",
        program_code='read -r args; echo "hello $args"',
    )
    result = await tools.run_custom_tool("greet", '{"who": "sam"}')

    assert created["status"] == "created"
    assert (tmp_path / "scripts" / f"{created['id']}.sh").exists()
    assert result == {"stdout": 'hello {"who": "sam"}'}
    assert [event.payload.name for event in published] == ["greet"]
    assert [tool.name for tool in registry.list_tools()] == ["greet"]
