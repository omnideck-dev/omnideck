"""Only the resource request's explicit token rejection triggers renewal."""

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from mcp_protocol import MCPRequestError, mcp_http_client
from tests.integration.mcp_protocol.fixtures import BearerAuth


@pytest.mark.parametrize('method,status,challenge,renew', [
    ('POST', 401, 'Bearer error="invalid_token"', True),
    ('GET', 401, 'Bearer error="invalid_token"', False),
    ('POST', 403, 'Bearer error="insufficient_scope"', False),
    ('POST', 401, '', False),
    ('POST', 200, '', False),
])
async def test_mcp_renewal_signal_requires_resource_post_rejection(method, status, challenge, renew):
    async def handle(request):
        assert request.headers['Authorization'] == 'Bearer access'
        headers = {'WWW-Authenticate': challenge} if challenge else {}
        return web.json_response({'error': 'unauthorized'}, status=status, headers=headers)

    app = web.Application()
    app.router.add_route('*', '/mcp', handle)
    async with TestServer(app) as server:
        endpoint = str(server.make_url('/mcp'))
        async with mcp_http_client(auth=BearerAuth('access'), endpoint=endpoint, background=False) as client:
            if renew:
                with pytest.raises(MCPRequestError) as error:
                    await client.request(method, endpoint)
                assert error.value.code == 'AUTH'
            else:
                response = await client.request(method, endpoint)
                assert response.status_code == status
