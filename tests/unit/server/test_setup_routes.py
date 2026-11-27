"""The setup API: environment defaults and the wizard's finish step."""

from __future__ import annotations

from pathlib import Path

import pytest

from artifacts import ArtifactStore
from conversations import ConversationFiles
from migrations import WELCOME_CONVERSATION_ID, WELCOME_DASHBOARD_FILENAME

from tests.unit.server.support import StubProviders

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


def _seed_welcome(vc_dir: Path, conversation_files: ConversationFiles, artifacts: ArtifactStore) -> None:
    dashboard = vc_dir / WELCOME_DASHBOARD_FILENAME
    dashboard.write_text("<html></html>")
    conversation_files.ensure_conversation(WELCOME_CONVERSATION_ID, title="Welcome", profile_id="omnideck")
    artifacts.record(
        conversation_id=WELCOME_CONVERSATION_ID, path=str(dashboard), filename=WELCOME_DASHBOARD_FILENAME,
        content_type="text/html", agent_name="omnideck", sent_at="2026-01-01T00:00:00",
    )


async def _complete(start_server) -> dict:
    client = await start_server(providers=StubProviders(lambda _name: object()))
    response = await client.post("/api/setup/complete", json=COMPLETE)
    assert response.status == 200
    return await response.json()


async def test_first_setup_completion_offers_the_welcome_dashboard(start_server, vc_dir: Path, conversation_files, artifacts, settings) -> None:
    _seed_welcome(vc_dir, conversation_files, artifacts)
    body = await _complete(start_server)
    assert body["setup_complete"] is True
    assert body["welcome"]["conversation_id"] == WELCOME_CONVERSATION_ID
    assert body["welcome"]["artifact"]["filename"] == WELCOME_DASHBOARD_FILENAME
    assert settings.load()["title_model"] == "test-model"


async def test_welcome_is_not_offered_once_its_conversation_is_archived(start_server, vc_dir: Path, conversation_files, artifacts, settings) -> None:
    _seed_welcome(vc_dir, conversation_files, artifacts)
    conversation_files.archive_conversation(WELCOME_CONVERSATION_ID)
    assert (await _complete(start_server))["welcome"] is None


async def test_repeated_setup_completion_does_not_offer_welcome_content(start_server, vc_dir: Path, conversation_files, artifacts, settings) -> None:
    _seed_welcome(vc_dir, conversation_files, artifacts)
    settings.save({"setup_complete": True})
    assert (await _complete(start_server))["welcome"] is None


async def test_unconfigured_provider_fails_setup_without_marking_it_complete(start_server, settings) -> None:
    def provider_for(name: str):
        raise ValueError(f"Provider {name!r} is not configured")

    client = await start_server(providers=StubProviders(provider_for))
    response = await client.post("/api/setup/complete", json=COMPLETE)
    assert response.status == 400
    assert settings.load()["setup_complete"] is False
