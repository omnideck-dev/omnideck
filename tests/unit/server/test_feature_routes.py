"""The feature state exposed to the frontend."""

import pytest

from settings import load_config
from settings import save_settings

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("setting_name", ["custom_apps", "custom_tools", "goals"])
@pytest.mark.parametrize("enabled", [False, True])
async def test_user_feature_comes_from_settings(start_server, setting_name: str, enabled: bool) -> None:
    save_settings({f"{setting_name}_enabled": enabled})
    client = await start_server()
    response = await client.get("/api/features")
    assert response.status == 200
    assert (await response.json())[setting_name] is enabled


@pytest.mark.parametrize("enabled", [False, True])
async def test_desktop_feature_comes_from_config(start_server, monkeypatch, enabled: bool) -> None:
    monkeypatch.setattr(load_config().features, "desktop", enabled)
    client = await start_server()
    assert (await (await client.get("/api/features")).json())["desktop"] is enabled
