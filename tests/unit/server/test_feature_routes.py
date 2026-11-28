"""The feature state exposed to the frontend."""

import pytest

from settings import FeaturesConfig

from tests.unit.server.support import app_config

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("setting_name", ["custom_apps", "custom_tools", "goals"])
@pytest.mark.parametrize("enabled", [False, True])
async def test_user_feature_comes_from_settings(start_server, settings, setting_name: str, enabled: bool) -> None:
    settings.save({f"{setting_name}_enabled": enabled})
    client = await start_server()
    response = await client.get("/api/features")
    assert response.status == 200
    assert (await response.json())[setting_name] is enabled


@pytest.mark.parametrize("enabled", [False, True])
async def test_desktop_feature_comes_from_config(start_server, tmp_path, vc_dir, enabled: bool) -> None:
    config = app_config(tmp_path, vc_dir, features=FeaturesConfig(desktop=enabled))
    client = await start_server(config=config)
    assert (await (await client.get("/api/features")).json())["desktop"] is enabled
