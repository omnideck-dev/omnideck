"""Adding a provider over the app's HTTP route with real settings, and for brokered ones the real supervisor, vault and broker."""

from dataclasses import replace

from aiohttp import web
from aiohttp.test_utils import TestServer
from integration_catalog import model_provider_catalog
from integrations import call_supervisor
from providers import ConnectedProviders
from settings import SettingsFile
from tests.local_supervisor import LocalSupervisor

GOOD_KEY = "sk-ant-good-key-0123456789"
BAD_KEY = "sk-ant-bad-key-0123456789"


async def list_models(request: web.Request) -> web.Response:
    if request.headers.get("x-api-key") != GOOD_KEY:
        return web.json_response(
            {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}},
            status=401,
        )
    return web.json_response({
        "data": [{
            "id": "claude-test",
            "type": "model",
            "display_name": "Claude Test",
            "created_at": "2026-01-01T00:00:00Z",
        }],
        "has_more": False,
        "first_id": "claude-test",
        "last_id": "claude-test",
    })


async def list_openai_models(_request: web.Request) -> web.Response:
    return web.json_response({"object": "list", "data": [{"id": "local-test", "object": "model", "owned_by": "test"}]})


def openai_compat_upstream() -> web.Application:
    app = web.Application()
    app.router.add_get("/v1/models", list_openai_models)
    return app


async def test_failed_direct_add_saves_nothing_so_a_retry_succeeds(start_server, tmp_path) -> None:
    async with TestServer(openai_compat_upstream()) as upstream:
        settings = SettingsFile(tmp_path)
        providers = ConnectedProviders(settings, sockets_dir=tmp_path / "sockets", use_fake=False)
        client = await start_server(providers=providers)

        wrong_url = str(upstream.make_url("/wrong"))
        failed = await client.post("/api/providers", json={"name": "openai_compat", "base_url": wrong_url})
        assert failed.status == 503
        assert (await failed.json())["base_url"] == wrong_url
        assert settings.load().get("direct_providers", {}) == {}
        assert (await (await client.get("/api/providers")).json())["providers"] == []

        right_url = str(upstream.make_url("/v1"))
        accepted = await client.post("/api/providers", json={"name": "openai_compat", "base_url": right_url})
        assert accepted.status == 201, await accepted.text()
        assert [model["name"] for model in (await accepted.json())["models"]] == ["local-test"]
        assert settings.load()["direct_providers"] == {"openai_compat": {"base_url": right_url}}


async def test_failed_direct_re_add_keeps_the_provider_saved_before(start_server, tmp_path) -> None:
    async with TestServer(openai_compat_upstream()) as upstream:
        settings = SettingsFile(tmp_path)
        providers = ConnectedProviders(settings, sockets_dir=tmp_path / "sockets", use_fake=False)
        client = await start_server(providers=providers)
        right_url = str(upstream.make_url("/v1"))
        first = await client.post("/api/providers", json={"name": "openai_compat", "base_url": right_url})
        assert first.status == 201, await first.text()

        failed = await client.post(
            "/api/providers", json={"name": "openai_compat", "base_url": str(upstream.make_url("/wrong"))},
        )

        assert failed.status == 503
        assert settings.load()["direct_providers"] == {"openai_compat": {"base_url": right_url}}
        assert [model.name for model in await providers.get_client("openai_compat").list_models()] == ["local-test"]


async def test_add_with_a_rejected_key_saves_nothing_so_a_retry_succeeds(start_server, tmp_path_factory) -> None:
    upstream_app = web.Application()
    upstream_app.router.add_get("/v1/models", list_models)
    async with TestServer(upstream_app) as upstream:
        entry = replace(
            model_provider_catalog()["llm_anthropic"],
            driver_config={"LLM_PROVIDER": "anthropic", "LLM_BASE_URL": str(upstream.make_url("/"))},
        )
        root = tmp_path_factory.mktemp("providers")
        supervisor = LocalSupervisor(root, {entry.slug: entry})

        async def ask(verb, args):
            return await call_supervisor(verb, args, app_sock_path=supervisor.app_sock_path)

        await supervisor.start()
        try:
            providers = ConnectedProviders(SettingsFile(root / "home"), sockets_dir=supervisor.sockets_dir, use_fake=False)
            client = await start_server(supervisor=ask, providers=providers)

            rejected = await client.post("/api/providers", json={"name": "anthropic", "api_key": BAD_KEY})
            assert rejected.status == 503
            assert "invalid x-api-key" in (await rejected.json())["message"]
            assert (await ask("list", {"kind": "model_provider"}))["connections"] == []

            accepted = await client.post("/api/providers", json={"name": "anthropic", "api_key": GOOD_KEY})
            assert accepted.status == 201, await accepted.text()
            assert [model["name"] for model in (await accepted.json())["models"]] == ["claude-test"]
            listed = await (await client.get("/api/providers")).json()
            assert [(p["name"], p["kind"]) for p in listed["providers"]] == [("anthropic", "brokered")]
        finally:
            await supervisor.stop()
