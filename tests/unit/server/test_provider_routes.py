"""The providers API: direct providers in settings, brokered ones in the supervisor."""

from __future__ import annotations

import pytest

from providers import ModelInfo, ProviderError

from tests.unit.server.support import FakeSupervisor, StubProviders

pytestmark = pytest.mark.unit

# A wrong URL that lands on a reverse proxy returns an HTML error page; the
# client hands the whole page back as the error string.
_NGINX_404 = (
    "<html>\r\n<head><title>404 Not Found</title></head>\r\n<body>\r\n"
    "<center><h1>404 Not Found</h1></center>\r\n"
    "<hr><center>nginx/1.24.0 (Ubuntu)</center>\r\n</body>\r\n</html>\r\n"
    " (status code: 404)"
)


class ModelClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def list_models(self):
        if self.error is not None:
            raise self.error
        return [ModelInfo(name="gpt-test", request_format="openai_chat")]


async def _probe_message(start_server, error: str) -> str:
    """The message a failed probe of a newly added direct provider reports."""
    client = await start_server(providers=StubProviders(lambda _name: ModelClient(ProviderError(error))))
    response = await client.post("/api/providers", json={"name": "ollama", "base_url": "http://localhost:11434"})
    assert response.status == 503
    return (await response.json())["message"]


async def test_html_error_page_collapses_to_one_line_with_its_status(start_server) -> None:
    message = await _probe_message(start_server, _NGINX_404)
    assert message == "The server returned an unexpected response (HTTP 404)."


async def test_html_error_page_without_status_collapses(start_server) -> None:
    message = await _probe_message(start_server, "<html><body>Bad Gateway</body></html>")
    assert message == "The server returned an unexpected response."


async def test_plain_error_message_passes_through(start_server) -> None:
    assert await _probe_message(start_server, "Connection refused") == "Connection refused"


async def test_error_message_credentials_are_scrubbed(start_server) -> None:
    message = await _probe_message(start_server, "auth failed for sk-abcdef0123456789 using Bearer sometoken")
    assert "sk-abcdef0123456789" not in message
    assert "sk-***" in message
    assert "Bearer ***" in message


async def test_provider_list_reads_only_the_model_provider_domain(start_server) -> None:
    supervisor = FakeSupervisor(list={"connections": [
        {"id": "llm_openai", "slug": "llm_openai", "kind": "model_provider", "state": "running"},
    ]})
    client = await start_server(supervisor=supervisor)
    body = await (await client.get("/api/providers")).json()
    assert supervisor.calls == [("list", {"kind": "model_provider"})]
    assert [(p["name"], p["kind"]) for p in body["providers"]] == [("openai", "brokered")]
    assert body["brokered_available"] is True


async def test_brokered_provider_add_has_no_integration_permissions(start_server) -> None:
    supervisor = FakeSupervisor(add={"id": "llm_openai", "kind": "model_provider"})
    client = await start_server(supervisor=supervisor, providers=StubProviders(lambda _name: ModelClient()))
    response = await client.post("/api/providers", json={"name": "openai", "api_key": "sk-test"})
    assert response.status == 201
    (verb, args), = supervisor.calls
    assert verb == "add"
    assert args["kind"] == "model_provider"
    assert "permissions" not in args
    assert "operation_grants" not in args


async def test_provider_list_keeps_direct_providers_when_supervisor_is_down(start_server, settings) -> None:
    settings.save({"direct_providers": {"ollama": {"base_url": "http://localhost:11434"}}})
    client = await start_server()
    response = await client.get("/api/providers")
    body = await response.json()
    assert response.status == 200
    assert [p["name"] for p in body["providers"]] == ["ollama"]
    assert body["brokered_available"] is False


async def test_brokered_provider_update_uses_transactional_reconnect(start_server) -> None:
    supervisor = FakeSupervisor(
        list={"connections": [{"id": "llm_openai", "slug": "llm_openai", "kind": "model_provider"}]},
        reconnect={"id": "llm_openai", "kind": "model_provider"},
    )
    client = await start_server(supervisor=supervisor, providers=StubProviders(lambda _name: ModelClient()))
    response = await client.patch("/api/providers/openai", json={"api_key": "sk-new"})
    assert response.status == 200
    assert supervisor.calls[-1] == (
        "reconnect",
        {"id": "llm_openai", "kind": "model_provider", "auth_blob": {"api_key": "sk-new"}},
    )
    assert all(verb != "remove" for verb, _args in supervisor.calls)


async def test_add_aperture_normalizes_and_stores_a_direct_provider(start_server, settings) -> None:
    settings.save({"aperture_enabled": True})
    providers = StubProviders(lambda _name: ModelClient())
    client = await start_server(providers=providers)

    response = await client.post("/api/providers", json={"name": "aperture", "base_url": "ai.example.ts.net/ui/chat"})

    assert response.status == 201
    assert (await response.json())["provider"]["base_url"] == "http://ai.example.ts.net"
    assert settings.load()["direct_providers"] == {"aperture": {"base_url": "http://ai.example.ts.net"}}
    assert "aperture" in providers.resets


async def test_failed_aperture_add_reports_the_cleaned_address_it_tried(start_server, settings) -> None:
    settings.save({"aperture_enabled": True})
    client = await start_server(providers=StubProviders(lambda _name: ModelClient(ProviderError("no models"))))

    response = await client.post("/api/providers", json={"name": "aperture", "base_url": "http://ai.example.ts.net/v1"})

    assert response.status == 503
    assert (await response.json())["base_url"] == "http://ai.example.ts.net"
    assert settings.load()["direct_providers"] == {}


async def test_add_aperture_rejects_api_keys(start_server, settings) -> None:
    settings.save({"aperture_enabled": True})
    client = await start_server()

    response = await client.post(
        "/api/providers", json={"name": "aperture", "base_url": "http://ai.example.ts.net", "api_key": "not-needed"},
    )

    assert response.status == 400
    assert "does not use an API key" in (await response.json())["error"]
    assert settings.load()["direct_providers"] == {}


async def test_add_aperture_is_refused_until_the_experiment_is_on(start_server, settings) -> None:
    client = await start_server()

    response = await client.post("/api/providers", json={"name": "aperture", "base_url": "http://ai.example.ts.net"})

    assert response.status == 403
    assert "Experimental" in (await response.json())["error"]
    assert settings.load()["direct_providers"] == {}


async def test_update_aperture_is_refused_until_the_experiment_is_on(start_server, settings) -> None:
    saved = {"direct_providers": {"aperture": {"base_url": "http://old.example.ts.net"}}}
    settings.save(saved)
    client = await start_server()

    response = await client.patch("/api/providers/aperture", json={"base_url": "http://ai.example.ts.net"})

    assert response.status == 403
    assert settings.load()["direct_providers"] == saved["direct_providers"]


@pytest.mark.parametrize(("enabled", "expected"), [(False, ["ollama"]), (True, ["ollama", "aperture"])])
async def test_provider_list_shows_aperture_only_when_the_experiment_is_on(
    start_server, settings, enabled: bool, expected: list[str],
) -> None:
    settings.save({
        "aperture_enabled": enabled,
        "direct_providers": {
            "ollama": {"base_url": "http://localhost:11434"},
            "aperture": {"base_url": "http://ai.example.ts.net"},
        },
    })
    client = await start_server(supervisor=FakeSupervisor(list={"connections": []}))

    body = await (await client.get("/api/providers")).json()

    assert [provider["name"] for provider in body["providers"]] == expected


@pytest.mark.parametrize("enabled", [False, True])
async def test_catalog_lists_connectable_providers_in_display_order(start_server, settings, enabled: bool) -> None:
    settings.save({"aperture_enabled": enabled})
    client = await start_server()

    response = await client.get("/api/providers/catalog")

    assert response.status == 200
    providers = (await response.json())["providers"]
    expected = ["ollama", "openai_compat", "anthropic", "openai", "openrouter"]
    if enabled:
        expected.insert(1, "aperture")
    assert [provider["name"] for provider in providers] == expected
    anthropic = next(provider for provider in providers if provider["name"] == "anthropic")
    assert anthropic == {
        "name": "anthropic",
        "label": "Anthropic",
        "description": "Claude models via API",
        "icon": "bi-cloud",
        "base_url": "none",
        "api_key": "required",
        "key_hint": "sk-ant-...",
        "url_hint": None,
    }


async def test_add_rejects_a_key_for_providers_that_take_none(start_server, settings) -> None:
    client = await start_server()

    response = await client.post(
        "/api/providers", json={"name": "ollama", "base_url": "http://localhost:11434", "api_key": "not-needed"},
    )

    assert response.status == 400
    assert (await response.json())["error"] == "Ollama does not use an API key"
    assert settings.load()["direct_providers"] == {}
