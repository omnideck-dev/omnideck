"""Tests for the datetime tool."""

import pytest

from tools import datetime_tool


@pytest.mark.unit
def test_datetime_tool_success():
    """datetime_tool returns a non-empty datetime string and timezone."""
    result = datetime_tool()
    assert result.status == "success"
    assert result.datetime
    assert result.timezone
    assert result.error_message is None
