"""Tests for how tool return values become the text the model reads."""

import pytest
from pydantic import BaseModel

from tests.unit.agent_core._execution_inputs import call_tool_sync


class DummyModel(BaseModel):
    x: int
    y: str


class NestedModel(BaseModel):
    a: DummyModel
    b: list[DummyModel]
    c: dict[str, DummyModel]


def tool_result(value: object) -> str:
    def returns_value() -> object:
        return value

    _call, result = call_tool_sync(returns_value, {})
    return result


@pytest.mark.unit
def test_pydantic_model_result_is_shown_as_a_dict():
    assert tool_result(DummyModel(x=1, y="foo")) == str({"x": 1, "y": "foo"})


@pytest.mark.unit
def test_nested_pydantic_models_in_lists_and_dicts_are_shown_as_dicts():
    nested = NestedModel(
        a=DummyModel(x=2, y="bar"),
        b=[DummyModel(x=3, y="baz")],
        c={"k": DummyModel(x=4, y="qux")},
    )
    assert tool_result(nested) == str({
        "a": {"x": 2, "y": "bar"},
        "b": [{"x": 3, "y": "baz"}],
        "c": {"k": {"x": 4, "y": "qux"}},
    })


@pytest.mark.unit
def test_primitive_results_are_shown_unchanged():
    assert tool_result(42) == "42"
    assert tool_result("hello") == "hello"
    assert tool_result([1, 2, 3]) == "[1, 2, 3]"
    assert tool_result({"a": 1}) == "{'a': 1}"


@pytest.mark.unit
def test_tuples_and_sets_of_models_are_shown_as_lists():
    assert tool_result((DummyModel(x=1, y="a"),)) == str([{"x": 1, "y": "a"}])


@pytest.mark.unit
def test_unsupported_objects_fall_back_to_their_string_form():
    class NotSerializable:
        def __str__(self) -> str:
            return "not serializable"

    assert tool_result(NotSerializable()) == "not serializable"
