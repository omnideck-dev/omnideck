from __future__ import annotations

import pytest

from browser import BrowserToolError
from tools import press_keys


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_keys_delegates_and_renders(page_tab) -> None:
    result = await press_keys(["Enter"], tab="1")

    assert page_tab.document_double.calls == [("press_keys", ["Enter"])]
    assert "[Page:" in result
    assert page_tab.render_count == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_press_keys_rejects_empty_list() -> None:
    with pytest.raises(BrowserToolError):
        await press_keys([], tab="1")
