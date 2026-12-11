"""MCP setup routes; provider tokens never cross the browser boundary."""

import json
import re
import secrets

from aiohttp import web

from integrations import MCPOAuthAdapter, NewConnection, Reconnect, SupervisorError
from server._brokering import SUPERVISOR_CALL_KEY
from server._integration_catalog import INTEGRATION_CATALOG_KEY
from server._integrations_http import error_response

from ._app_keys import MCP_REDIRECT_KEY, SETUP_KEY


async def connection_settings(request: web.Request) -> web.Response:
    redirect_uri = request.app[MCP_REDIRECT_KEY]
    settings: dict[str, object] = {"redirect_uri": redirect_uri}
    entry = request.app[INTEGRATION_CATALOG_KEY].get(request.query.get("slug", ""))
    if entry is not None and entry.mcp_preset is not None and entry.mcp_preset.manifest is not None:
        settings["manifest"] = entry.mcp_preset.manifest(redirect_uri)
    if connection_id := request.query.get("connection_id"):
        try:
            settings["connection"] = await request.app[SUPERVISOR_CALL_KEY]("mcp_setup_settings", {"id": connection_id})
        except (SupervisorError, OSError):
            return error_response("UPSTREAM", "Could not load the saved sign-in settings. Close setup and try again.")
    return web.json_response(settings, headers={"Cache-Control": "no-store"})


async def start(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("Connection settings are required.")
        allowed = {"slug", "label", "endpoint", "client_id", "issuer", "scopes", "reconnect_id"}
        if set(body) - allowed or any(not isinstance(value, str) or len(value) > 4096 for value in body.values()):
            raise ValueError("Invalid connection settings.")
        entry = request.app[INTEGRATION_CATALOG_KEY].get(body.get("slug", ""))
        if entry is None or entry.driver_id != "remote.mcp":
            raise ValueError("Choose an MCP integration.")
        if not body.get("label", "").strip():
            raise ValueError("Connection name is required.")
        if preset := entry.mcp_preset:
            if set(body) - {"slug", "label", "client_id", "reconnect_id"}:
                raise ValueError(f"{entry.title} sign-in settings cannot be overridden.")
            client_id = body.get("client_id", "").strip()
            if not re.fullmatch(preset.client_id_pattern, client_id):
                return error_response("BAD_REQUEST", preset.client_id_help)
            body.update(endpoint=preset.endpoint, issuer=preset.issuer,
                        client_id=client_id, scopes=" ".join(preset.scopes))
        elif not body.get("endpoint"):
            raise ValueError("Server URL is required.")
        if body.get("reconnect_id"):
            records = await request.app[SUPERVISOR_CALL_KEY]("list", {"kind": "integration"})
            existing = next((item for item in records["connections"] if item["id"] == body["reconnect_id"]), None)
            if existing is None or existing["slug"] != entry.slug:
                raise ValueError("The integration to reconnect was not found.")
        target = (Reconnect(body["reconnect_id"]) if body.get("reconnect_id") else
                  NewConnection(entry.slug, body["label"], secrets.token_hex(8), ()))
        pending = await request.app[SETUP_KEY].start(
            MCPOAuthAdapter(body), target,
            redirect_uri=request.app[MCP_REDIRECT_KEY],
        )
    except (ValueError, json.JSONDecodeError):
        return error_response("BAD_REQUEST", "Check the connection settings and try again.")
    except (SupervisorError, OSError):
        return error_response("UPSTREAM", "Could not start sign-in. Check the server and retry.")
    return web.json_response({**pending.public_status(), "authorize_url": pending.browser.authorize_url}, headers={"Cache-Control": "no-store"})
