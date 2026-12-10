"""Tests for the settings API route handlers."""

from __future__ import annotations

import pytest

from tests.unit.server.support import StubProviders

pytestmark = pytest.mark.unit

_OUTPUT_CAPS = {"vision": 2048, "compaction": 8192, "title": 50}


async def test_settings_include_the_output_limit_each_helper_role_uses(start_server, settings) -> None:
    settings.save({"vision_model": "m"})
    client = await start_server()

    body = await (await client.get("/api/settings")).json()

    assert body["vision_model"] == "m"
    assert body["utility_output_caps"] == _OUTPUT_CAPS


async def test_saving_settings_returns_the_output_limits(start_server) -> None:
    client = await start_server()

    response = await client.put("/api/settings", json={"vision_model": "m"})

    assert response.status == 200
    body = await response.json()
    assert body["vision_model"] == "m"
    assert body["utility_output_caps"] == _OUTPUT_CAPS


async def test_changing_direct_providers_forgets_every_cached_client(start_server) -> None:
    providers = StubProviders()
    client = await start_server(providers=providers)

    response = await client.put(
        "/api/settings", json={"direct_providers": {"ollama": {"base_url": "http://localhost:11434"}}},
    )

    assert response.status == 200
    assert providers.resets == [None]


async def test_other_settings_keep_cached_clients(start_server) -> None:
    providers = StubProviders()
    client = await start_server(providers=providers)

    assert (await client.put("/api/settings", json={"vision_model": "m"})).status == 200

    assert providers.resets == []
