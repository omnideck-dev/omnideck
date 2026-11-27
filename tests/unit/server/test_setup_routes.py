"""The setup API: environment defaults and the wizard's finish step."""

from __future__ import annotations

from pathlib import Path

import pytest

from artifacts import record_artifact
from conversations import archive_conversation, ensure_conversation
from migrations import WELCOME_CONVERSATION_ID, WELCOME_DASHBOARD_FILENAME
from settings import load_settings, save_settings

pytestmark = pytest.mark.unit

COMPLETE = {"provider": "ollama", "main_model": "test-model"}


async def test_setup_defaults_returns_ollama_host_from_environment(start_server, monkeypatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "  http://host-gateway:11434  ")
    client = await start_server()
    resp = await client.get("/api/setup/defaults")
    assert resp.status == 200
    assert (await resp.json())["ollama_host"] == "http://host-gateway:11434"


async def test_setup_defaults_returns_null_without_ollama_host(start_server, monkeypatch) -> None:
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    client = await start_server()
    assert (await (await client.get("/api/setup/defaults")).json())["ollama_host"] is None


def _seed_welcome(vc_home: Path) -> None:
    dashboard = vc_home / WELCOME_DASHBOARD_FILENAME
    dashboard.write_text("<html></html>")
    ensure_conversation(WELCOME_CONVERSATION_ID, title="Welcome", profile_id="omnideck")
    record_artifact(
        conversation_id=WELCOME_CONVERSATION_ID, path=str(dashboard), filename=WELCOME_DASHBOARD_FILENAME,
        content_type="text/html", agent_name="omnideck", sent_at="2026-01-01T00:00:00",
    )


async def _complete(start_server) -> dict:
    client = await start_server(provider_for=lambda _name: object())
    response = await client.post("/api/setup/complete", json=COMPLETE)
    assert response.status == 200
    return await response.json()


async def test_first_setup_completion_offers_the_welcome_dashboard(start_server, vc_home: Path) -> None:
    _seed_welcome(vc_home)
    body = await _complete(start_server)
    assert body["setup_complete"] is True
    assert body["welcome"]["conversation_id"] == WELCOME_CONVERSATION_ID
    assert body["welcome"]["artifact"]["filename"] == WELCOME_DASHBOARD_FILENAME
    assert load_settings()["title_model"] == "test-model"


async def test_welcome_is_not_offered_once_its_conversation_is_archived(start_server, vc_home: Path) -> None:
    _seed_welcome(vc_home)
    archive_conversation(WELCOME_CONVERSATION_ID)
    assert (await _complete(start_server))["welcome"] is None


async def test_repeated_setup_completion_does_not_offer_welcome_content(start_server, vc_home: Path) -> None:
    _seed_welcome(vc_home)
    save_settings({"setup_complete": True})
    assert (await _complete(start_server))["welcome"] is None


async def test_unconfigured_provider_fails_setup_without_marking_it_complete(start_server) -> None:
    def provider_for(name: str):
        raise ValueError(f"Provider {name!r} is not configured")

    client = await start_server(provider_for=provider_for)
    response = await client.post("/api/setup/complete", json=COMPLETE)
    assert response.status == 400
    assert load_settings()["setup_complete"] is False
