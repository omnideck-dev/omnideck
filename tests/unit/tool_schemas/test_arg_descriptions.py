"""Google-style Args sections become parameter descriptions."""

import inspect

import pytest

from tool_schemas import callable_to_json_schema

pytestmark = pytest.mark.unit


def arg_descriptions(docstring: str | None, *names: str) -> dict[str, str]:
    def tool(): ...

    tool.__doc__ = docstring
    tool.__signature__ = inspect.Signature(
        [inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY) for name in names]
    )
    properties = callable_to_json_schema(tool)["function"]["parameters"]["properties"]
    return {name: prop["description"] for name, prop in properties.items() if "description" in prop}


def test_none_docstring():
    assert arg_descriptions(None, "x") == {}


def test_empty_docstring():
    assert arg_descriptions("", "x") == {}


def test_no_args_section():
    assert arg_descriptions("Just a summary.\n\nSome details.", "x") == {}


def test_simple_args():
    doc = """Do something.

    Args:
        name: The user's name.
        age: The user's age.
    """
    result = arg_descriptions(doc, "name", "age")
    assert result == {
        "name": "The user's name.",
        "age": "The user's age.",
    }


def test_args_with_type_annotations():
    doc = """Execute a command.

    Args:
        cmd (str): The bash command to execute.
        timeout (float): Max seconds to wait. Default 600.
    """
    result = arg_descriptions(doc, "cmd", "timeout")
    assert result == {
        "cmd": "The bash command to execute.",
        "timeout": "Max seconds to wait. Default 600.",
    }


def test_multiline_arg_description():
    doc = """Process data.

    Args:
        query: The search query to run against the
            database. Supports wildcards.
        limit: Maximum results.
    """
    result = arg_descriptions(doc, "query", "limit")
    assert result["query"] == "The search query to run against the database. Supports wildcards."
    assert result["limit"] == "Maximum results."


def test_args_section_ends_at_returns():
    doc = """Compute.

    Args:
        x: First value.

    Returns:
        The sum.
    """
    result = arg_descriptions(doc, "x")
    assert result == {"x": "First value."}
    assert "Returns" not in result


def test_args_section_ends_at_raises():
    doc = """Compute.

    Args:
        x: First value.

    Raises:
        ValueError: If x is negative.
    """
    result = arg_descriptions(doc, "x")
    assert result == {"x": "First value."}


def test_arguments_keyword():
    """The 'Arguments:' header also works."""
    doc = """Do thing.

    Arguments:
        val: Some value.
    """
    result = arg_descriptions(doc, "val")
    assert result == {"val": "Some value."}


def test_real_world_run_bash_cmd():
    """Matches the actual run_bash_cmd docstring style."""
    doc = """Execute a bash command in the virtual computer container.

Runs one-shot commands under ``set -euo pipefail``. Package installs
(pip, npm, apt) are auto-promoted to root. Dev servers, watch mode, and
other long-running/blocking processes are blocked (exit code 126).

Args:
    cmd: The bash command to execute.
    timeout: Max seconds to wait. Default 600.

Returns:
    BashCmdResult: ``stdout``, ``stderr``, and ``exit_code``.
"""
    result = arg_descriptions(doc, "cmd", "timeout")
    assert result == {
        "cmd": "The bash command to execute.",
        "timeout": "Max seconds to wait. Default 600.",
    }
