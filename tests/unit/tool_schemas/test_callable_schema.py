"""Tests for callable_to_json_schema conversion."""

from typing import Any

import pytest

from tool_schemas import callable_to_json_schema

pytestmark = pytest.mark.unit


def test_simple_function():
    def greet(name: str) -> str:
        """Say hello to someone."""
        return f"Hello, {name}!"

    schema = callable_to_json_schema(greet)
    assert schema["type"] == "function"
    func = schema["function"]
    assert func["name"] == "greet"
    assert func["description"] == "Say hello to someone."
    params = func["parameters"]
    assert params["type"] == "object"
    assert params["properties"] == {"name": {"type": "string"}}
    assert params["required"] == ["name"]


def test_multiple_params_with_defaults():
    def search(query: str, limit: int = 10, verbose: bool = False) -> list[str]:
        """Search for items."""
        return []

    schema = callable_to_json_schema(search)
    func = schema["function"]
    assert func["name"] == "search"
    params = func["parameters"]
    assert set(params["properties"]) == {"query", "limit", "verbose"}
    assert params["properties"]["query"] == {"type": "string"}
    assert params["properties"]["limit"] == {"type": "integer"}
    assert params["properties"]["verbose"] == {"type": "boolean"}
    # Only query is required (limit and verbose have defaults)
    assert params["required"] == ["query"]


def test_stringized_annotations_are_resolved():
    """Tools under `from __future__ import annotations` carry string
    annotations; the converter must evaluate them, not collapse every
    param to the default string type."""
    # String-literal annotations mimic what PEP 563 stores at runtime.
    def tool(items: "list[str]", count: "int", to: "list[str] | str") -> "str":
        """A tool with stringized annotations."""

    props = callable_to_json_schema(tool)["function"]["parameters"]["properties"]
    assert props["items"] == {"type": "array", "items": {"type": "string"}}
    assert props["count"] == {"type": "integer"}
    assert props["to"] == {
        "anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "string"}],
    }


def test_no_params():
    def noop() -> None:
        """Do nothing."""

    schema = callable_to_json_schema(noop)
    params = schema["function"]["parameters"]
    assert params["properties"] == {}
    assert params["required"] == []


def test_no_docstring():
    def mystery(x: int) -> int:
        return x

    schema = callable_to_json_schema(mystery)
    assert schema["function"]["description"] == ""


def test_multiline_docstring_includes_body():
    def compute(x: float, y: float) -> float:
        """Compute the result.

        This is a longer description that should also appear.
        """
        return x + y

    schema = callable_to_json_schema(compute)
    assert schema["function"]["description"] == (
        "Compute the result. This is a longer description that should also appear."
    )


def test_description_stops_at_args_section():
    def fetch(url: str) -> str:
        """Fetch a URL.

        Supports HTTP and HTTPS. Follows redirects automatically.

        Args:
            url: The URL to fetch.

        Returns:
            The response body.
        """
        return ""

    schema = callable_to_json_schema(fetch)
    assert schema["function"]["description"] == (
        "Fetch a URL. Supports HTTP and HTTPS. Follows redirects automatically."
    )


def test_unannotated_params_default_to_string():
    def loose(a, b):
        """Loose typing."""

    schema = callable_to_json_schema(loose)
    props = schema["function"]["parameters"]["properties"]
    assert props["a"] == {"type": "string"}
    assert props["b"] == {"type": "string"}
    assert schema["function"]["parameters"]["required"] == ["a", "b"]


def test_complex_param_types():
    def process(
        tags: list[str],
        metadata: dict[str, Any],
        count: int | None = None,
    ) -> str:
        """Process data."""
        return ""

    schema = callable_to_json_schema(process)
    props = schema["function"]["parameters"]["properties"]
    assert props["tags"] == {"type": "array", "items": {"type": "string"}}
    assert props["metadata"] == {"type": "object"}
    assert props["count"] == {"type": "integer"}
    assert schema["function"]["parameters"]["required"] == ["tags", "metadata"]


def test_google_style_arg_descriptions_added():
    """Per-parameter descriptions from Google-style docstrings are included."""
    def run_cmd(cmd: str, timeout: float = 600.0) -> str:
        """Execute a bash command.

        Args:
            cmd: The bash command to execute.
            timeout: Max seconds to wait. Default 600.

        Returns:
            The command output.
        """
        return ""

    schema = callable_to_json_schema(run_cmd)
    props = schema["function"]["parameters"]["properties"]
    assert props["cmd"] == {
        "type": "string",
        "description": "The bash command to execute.",
    }
    assert props["timeout"] == {
        "type": "number",
        "description": "Max seconds to wait. Default 600.",
    }


def test_no_description_when_docstring_lacks_args_section():
    """Parameters have no description key when docstring has no Args section."""
    def simple(x: int) -> int:
        """Just a summary."""
        return x

    schema = callable_to_json_schema(simple)
    assert schema["function"]["parameters"]["properties"]["x"] == {"type": "integer"}
    assert "description" not in schema["function"]["parameters"]["properties"]["x"]


def test_pydantic_tool_arguments_expose_fields_and_hoist_referenced_definitions():
    from pydantic import BaseModel, Field

    class Address(BaseModel):
        city: str = Field(description="City to visit")

    class Visit(BaseModel):
        address: Address

    def book(visits: list[Visit]) -> None:
        """Book visits.

        Args:
            visits: Visits to arrange.
        """

    schema = callable_to_json_schema(book)["function"]["parameters"]
    item = schema["properties"]["visits"]["items"]
    assert item["type"] == "object"
    assert item["required"] == ["address"]
    assert item["properties"]["address"]["$ref"] == "#/$defs/Address"
    assert schema["$defs"]["Address"]["properties"]["city"]["description"] == "City to visit"
    assert "$defs" not in item
