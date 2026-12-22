"""Tests for the settings API route handlers."""

from __future__ import annotations

import pytest

from tests.fake_api import FakeApi
from tests.fake_llm_server import MODEL_PROVIDER, chat_completions_app, fake_model_settings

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


async def _model_names(client) -> list[str]:
    response = await client.get(f"/api/models?provider={MODEL_PROVIDER}")
    assert response.status == 200
    return [model["name"] for model in (await response.json())["models"]]


async def _model_server(aiohttp_server, models: dict[str, dict]) -> dict:
    server = await aiohttp_server(chat_completions_app(FakeApi(), models))
    return fake_model_settings(str(server.make_url("/v1")))


async def test_changing_a_direct_provider_address_lists_the_models_at_the_new_one(
    start_server, aiohttp_server, settings,
) -> None:
    settings.save(await _model_server(aiohttp_server, {"old": {}}))
    client = await start_server()
    assert await _model_names(client) == ["old"]

    response = await client.put("/api/settings", json=await _model_server(aiohttp_server, {"new": {}}))

    assert response.status == 200
    assert await _model_names(client) == ["new"]


async def test_other_settings_keep_the_listed_models(start_server, aiohttp_server, settings) -> None:
    models: dict[str, dict] = {"first": {}}
    settings.save(await _model_server(aiohttp_server, models))
    client = await start_server()
    assert await _model_names(client) == ["first"]
    models["second"] = {}

    assert (await client.put("/api/settings", json={"vision_model": "m"})).status == 200

    assert await _model_names(client) == ["first"]
