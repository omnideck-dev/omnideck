"""The settings the connection form needs before a user signs in to an MCP integration."""

from urllib.parse import urlsplit

from tests.e2e._api import ApiClient

SETTINGS = "/api/integrations/mcp/connection-settings"


def test_connection_settings_carry_a_manifest_only_for_an_integration_that_has_one(api_client: ApiClient) -> None:
    without_slug = api_client.get(SETTINGS)
    unknown_slug = api_client.get(f"{SETTINGS}?slug=no-such-integration")
    with_manifest = api_client.get(f"{SETTINGS}?slug=slack")

    assert without_slug.status == 200, without_slug.text
    assert set(without_slug.json()) == {"redirect_uri"}
    redirect_uri = without_slug.json()["redirect_uri"]
    assert urlsplit(redirect_uri).path == "/api/integrations/mcp/oauth/callback"
    assert unknown_slug.status == 200, unknown_slug.text
    assert unknown_slug.json() == {"redirect_uri": redirect_uri}
    assert with_manifest.status == 200, with_manifest.text
    assert set(with_manifest.json()) == {"redirect_uri", "manifest"}
    assert with_manifest.json()["redirect_uri"] == redirect_uri
    assert with_manifest.json()["manifest"]["oauth_config"]["redirect_urls"] == [redirect_uri]
