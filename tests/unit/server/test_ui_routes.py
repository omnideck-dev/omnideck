"""The custom.css route: blank by default, the user's own overrides once edited."""

from __future__ import annotations

from pathlib import Path

import pytest

from settings import load_config

pytestmark = pytest.mark.unit


@pytest.fixture
def custom_css() -> Path:
    return Path(load_config().settings.home_dir) / "custom.css"


async def test_starting_the_app_creates_a_blank_custom_css(start_server, custom_css: Path) -> None:
    assert not custom_css.exists()
    client = await start_server()
    assert custom_css.read_text(encoding="utf-8") == ""
    response = await client.get("/custom.css")
    assert response.status == 200
    assert await response.text() == ""
    assert response.headers["Cache-Control"] == "no-cache"


async def test_existing_custom_css_is_served_and_never_overwritten(start_server, custom_css: Path) -> None:
    custom_css.parent.mkdir(parents=True, exist_ok=True)
    custom_css.write_text(".foo { color: red; }", encoding="utf-8")
    client = await start_server()
    response = await client.get("/custom.css")
    assert await response.text() == ".foo { color: red; }"
    assert custom_css.read_text(encoding="utf-8") == ".foo { color: red; }"


async def test_custom_css_deleted_while_running_is_recreated_blank(start_server, custom_css: Path) -> None:
    client = await start_server()
    custom_css.unlink()
    response = await client.get("/custom.css")
    assert response.status == 200
    assert custom_css.read_text(encoding="utf-8") == ""
