"""Parameter type annotations become JSON schema types."""

import inspect
from typing import Any

import pytest

from tool_schemas import callable_to_json_schema

pytestmark = pytest.mark.unit


def param_schema(annotation: Any) -> dict[str, Any]:
    def tool(x): ...

    if annotation is not inspect.Parameter.empty:
        tool.__annotations__ = {"x": annotation}
    return callable_to_json_schema(tool)["function"]["parameters"]["properties"]["x"]


def test_str():
    assert param_schema(str) == {"type": "string"}


def test_int():
    assert param_schema(int) == {"type": "integer"}


def test_float():
    assert param_schema(float) == {"type": "number"}


def test_bool():
    assert param_schema(bool) == {"type": "boolean"}


def test_bare_list():
    assert param_schema(list) == {"type": "array"}


def test_bare_dict():
    assert param_schema(dict) == {"type": "object"}


def test_list_of_str():
    assert param_schema(list[str]) == {
        "type": "array",
        "items": {"type": "string"},
    }


def test_list_of_int():
    assert param_schema(list[int]) == {
        "type": "array",
        "items": {"type": "integer"},
    }


def test_dict_str_any():
    assert param_schema(dict[str, Any]) == {"type": "object"}


def test_optional_str():
    assert param_schema(str | None) == {"type": "string"}


def test_optional_int():
    assert param_schema(int | None) == {"type": "integer"}


def test_multi_member_union_becomes_anyof():
    """A list-or-scalar union advertises both shapes via anyOf."""
    assert param_schema(list[str] | str) == {
        "anyOf": [
            {"type": "array", "items": {"type": "string"}},
            {"type": "string"},
        ],
    }


def test_optional_multi_member_union_drops_none():
    """None is dropped from the anyOf; optionality rides on `required`."""
    assert param_schema(list[str] | str | None) == {
        "anyOf": [
            {"type": "array", "items": {"type": "string"}},
            {"type": "string"},
        ],
    }


def test_unannotated():
    """Missing annotation defaults to string."""
    assert param_schema(inspect.Parameter.empty) == {"type": "string"}


def test_any_type():
    assert param_schema(Any) == {"type": "string"}


def test_unknown_type_defaults_to_string():
    """An unrecognized type falls back to string."""

    class Custom:
        pass

    assert param_schema(Custom) == {"type": "string"}
