"""The providers API: direct providers in settings, brokered ones in the supervisor."""

from __future__ import annotations

import pytest

from llm import ModelInfo, ProviderError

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


class Provider:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def list_models(self):
        if self.error is not None:
            raise self.error
        return [ModelInfo(name="gpt-test")]


async def _probe_message(start_server, error: str) -> str:
    """The message a failed probe of a newly added direct provider reports."""
    client = await start_server(providers=StubProviders(lambda _name: Provider(ProviderError(error))))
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
    client = await start_server(supervisor=supervisor, providers=StubProviders(lambda _name: Provider()))
    response = await client.post("/api/providers", json={"name": "openai", "api_key": "sk-test"})
    assert response.status == 201
    (verb, args), = supervisor.calls
    assert verb == "add"
    assert args["kind"] == "model_provider"
    assert "permissions" not in args
    assert "operation_grants" not in args


async def test_brokered_provider_is_removed_when_its_probe_fails(start_server) -> None:
    supervisor = FakeSupervisor(add={"id": "llm_openai", "kind": "model_provider"}, remove={})
    client = await start_server(
        supervisor=supervisor,
        providers=StubProviders(lambda _name: Provider(ProviderError("Connection refused"))),
    )
    response = await client.post("/api/providers", json={"name": "openai", "api_key": "sk-test"})
    assert response.status == 503
    assert [verb for verb, _args in supervisor.calls] == ["add", "remove"]
    assert supervisor.calls[-1] == ("remove", {"id": "llm_openai"})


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
    client = await start_server(supervisor=supervisor, providers=StubProviders(lambda _name: Provider()))
    response = await client.patch("/api/providers/openai", json={"api_key": "sk-new"})
    assert response.status == 200
    assert supervisor.calls[-1] == (
        "reconnect",
        {"id": "llm_openai", "kind": "model_provider", "auth_blob": {"api_key": "sk-new"}},
    )
    assert all(verb != "remove" for verb, _args in supervisor.calls)
