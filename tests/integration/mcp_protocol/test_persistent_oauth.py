"""SDK authorization keeps an explicit scope ceiling through discovery."""

from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from mcp_protocol import OAuthStorage, PersistentOAuthProvider
from tests.integration.mcp_protocol.fixtures import authorization_server
from tests.integration.mcp_protocol.test_sdk_oauth import provider_for


async def test_explicit_scope_ceiling_survives_sdk_discovery():
    async with authorization_server() as state:
        storage = OAuthStorage()
        original = provider_for(state, storage)
        seen = []

        async def stop_at_redirect(url):
            seen.append(parse_qs(urlsplit(url).query)["scope"])
            raise ValueError("stop before consent")

        provider = PersistentOAuthProvider(
            storage=storage, server_url=state["endpoint"], client_metadata=original.context.client_metadata,
            redirect_handler=stop_at_redirect, callback_handler=original.context.callback_handler,
            requested_scopes="tools.read",
        )
        async with httpx2.AsyncClient(auth=provider, trust_env=False) as client:
            with pytest.raises(ValueError, match="stop before consent"):
                await client.get(state["endpoint"])
        assert seen == [["tools.read"]]
        assert state["exchanges"] == 0
