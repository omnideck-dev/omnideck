"""HTTP route handlers for the providers API.

Three handlers:

- ``GET /api/providers`` — list configured providers (direct + brokered).
- ``GET /api/providers/catalog`` — the providers a user can connect right now.
- ``POST /api/providers`` — add/configure a provider. For direct kinds
  (Ollama, Aperture, no-auth OpenAI-compatible) writes to ``settings.direct_providers``;
  for brokered kinds creates an ``llm_<name>`` model-provider connection via the
  supervisor. Probes the new provider and returns its model list (503 on
  unreachable).
- ``DELETE /api/providers/{name}`` — remove. Drops the settings entry for
  a direct provider or asks the supervisor to remove the brokered connection for
  a brokered one.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from aiohttp import web
from pydantic import BaseModel, ConfigDict, ValidationError

from integrations import SupervisorError
from providers import ProviderCatalog, ProviderError, available_providers, provider_available
from server._brokering import SUPERVISOR_CALL_KEY, SupervisorCall
from server._provider_lookup import PROVIDERS_KEY
from server._stores import SETTINGS_KEY
from settings import validate_base_url

logger = logging.getLogger(__name__)

# Patterns that could contain credentials — scrubbed before the message
# leaves the process. Same shape as the model routes' sanitizer.
_KEY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"sk-[A-Za-z0-9_-]{10,}"), "sk-***"),
    (re.compile(r"Bearer\s+\S+", re.IGNORECASE), "Bearer ***"),
]

# A wrong URL often lands on a reverse proxy or captive portal that answers
# with an HTML error page, and the client hands that page back as the error
# string. Detect the markup so we can collapse it instead of dumping it.
_HTML_RE = re.compile(r"<\s*(?:!doctype|html|head|body|title|center|h1)\b", re.IGNORECASE)
_STATUS_CODE_RE = re.compile(r"\(status code:\s*(\d{3})\)")


def _sanitize(msg: str) -> str:
    for pattern, replacement in _KEY_PATTERNS:
        msg = pattern.sub(replacement, msg)
    # Collapse a raw HTML page to one line, keeping the HTTP status if present.
    if _HTML_RE.search(msg):
        status = _STATUS_CODE_RE.search(msg)
        suffix = f" (HTTP {status.group(1)})" if status else ""
        return f"The server returned an unexpected response{suffix}."
    return msg


def _label(name: str) -> str:
    entry = ProviderCatalog.get(name)
    return entry.label if entry else name


async def _brokered_provider_connections(supervisor_call: SupervisorCall) -> list[dict[str, object]]:
    """Read model-provider records from their supervisor domain."""
    result = await supervisor_call("list", {"kind": "model_provider"})
    return list(result["connections"])


def _turned_off_error(name: str) -> web.Response:
    return web.json_response(
        {"error": f"{_label(name)} is experimental. Turn it on in Settings under Experimental first."},
        status=403,
    )


def _takes_no_key(name: str) -> bool:
    return ProviderCatalog[name].api_key == "none"


def _keyless_error(name: str) -> web.Response:
    return web.json_response(
        {"error": f"{_label(name)} does not use an API key"},
        status=400,
    )


# ── GET ──────────────────────────────────────────────────────────────────


async def handle_list_providers(request: web.Request) -> web.Response:
    """Return configured LLM providers.

    Direct-connect providers (Ollama, Aperture, no-auth OpenAI-compatible) come from
    ``settings.direct_providers``; brokered providers come from singleton
    ``llm_<name>`` model-provider connections in the supervisor.
    """
    settings = request.app[SETTINGS_KEY].load()

    providers: list[dict[str, object]] = []

    for name, entry in (settings.get("direct_providers") or {}).items():
        if not provider_available(name, settings):
            continue
        providers.append({
            "name": name,
            "label": _label(name),
            "kind": "direct",
            "base_url": entry.get("base_url"),
            "status": "configured",
        })

    brokered_available = True
    try:
        connections = await _brokered_provider_connections(request.app[SUPERVISOR_CALL_KEY])
    except (FileNotFoundError, ConnectionRefusedError, OSError, SupervisorError) as exc:
        # Direct providers remain usable even when the broker supervisor is
        # temporarily down. The response flag lets a future UI surface the
        # partial view without turning the whole Providers page into a 500.
        logger.warning("brokered providers unavailable while listing: %s", exc)
        connections = []
        brokered_available = False
    for connection in connections:
        slug = connection.get("slug")
        if not isinstance(slug, str) or not slug.startswith("llm_"):
            continue
        name = slug.removeprefix("llm_")
        providers.append({
            "name": name,
            "label": _label(name),
            "kind": "brokered",
            "status": connection.get("state") or "running",
        })

    return web.json_response({
        "providers": providers,
        "brokered_available": brokered_available,
    })


async def handle_provider_catalog(request: web.Request) -> web.Response:
    """Return the providers a user can connect right now, in display order."""
    return web.json_response({"providers": [
        {
            "name": entry.name,
            "label": entry.label,
            "description": entry.description,
            "icon": entry.icon,
            "base_url": entry.base_url,
            "api_key": entry.api_key,
            "key_hint": entry.key_hint,
            "url_hint": entry.url_hint,
        }
        for entry in available_providers(request.app[SETTINGS_KEY].load())
    ]})


# ── POST ─────────────────────────────────────────────────────────────────


class _AddProviderBody(BaseModel):
    """Schema for ``POST /api/providers``."""

    model_config = ConfigDict(extra="forbid")

    name: str
    base_url: str | None = None
    api_key: str | None = None


async def handle_add_provider(request: web.Request) -> web.Response:
    """Configure a provider, probe it, return its model list.

    Storage choice is implicit: ``api_key`` present → brokered (vault
    integration); absent → direct (``settings.direct_providers`` entry).
    """
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Invalid JSON"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Request body must be a JSON object"}, status=400)
    try:
        spec = _AddProviderBody(**body)
    except ValidationError as exc:
        logger.warning("invalid /api/providers body: %s", exc)
        return web.json_response({"error": "Unknown or invalid field"}, status=400)

    name = spec.name
    if name not in ProviderCatalog:
        return web.json_response(
            {"error": f"Unknown provider: {name!r}. "
                     f"Choose one of: {sorted(ProviderCatalog)}"},
            status=400,
        )

    if not provider_available(name, request.app[SETTINGS_KEY].load()):
        return _turned_off_error(name)

    if _takes_no_key(name) and spec.api_key:
        return _keyless_error(name)
    base_url = spec.base_url
    if base_url:
        try:
            base_url = ProviderCatalog[name].check_url(base_url)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    added: dict[str, Any] | None = None
    previous: object = None
    if spec.api_key:
        # Brokered: create the llm_<name> integration in the vault.
        auth_blob: dict[str, str] = {"api_key": spec.api_key}
        if base_url:
            # OpenAI-compat with a key needs the upstream URL stored alongside
            # the key so the broker knows where to forward.
            auth_blob["base_url"] = base_url
        try:
            added = await request.app[SUPERVISOR_CALL_KEY]("add", {
                "slug": f"llm_{name}",
                "kind": "model_provider",
                "label": _label(name),
                "auth_blob": auth_blob,
            })
        except (FileNotFoundError, ConnectionRefusedError, OSError) as exc:
            logger.warning("supervisor unreachable for provider add: %s", exc)
            return web.json_response(
                {"error": "Integrations service isn't running."},
                status=503,
            )
        except SupervisorError as exc:
            return web.json_response({"error": _sanitize(exc.message)}, status=400)
    else:
        # Direct: write the settings.direct_providers entry.
        if not base_url:
            return web.json_response(
                {"error": "base_url is required when no api_key is provided"},
                status=400,
            )
        try:
            validate_base_url(base_url)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        settings = request.app[SETTINGS_KEY].load()
        direct = dict(settings.get("direct_providers") or {})
        previous = direct.get(name)
        direct[name] = {"base_url": base_url}
        request.app[SETTINGS_KEY].save({"direct_providers": direct})

    request.app[PROVIDERS_KEY].reset_client(name)
    try:
        models = await request.app[PROVIDERS_KEY].get_client(name).list_models()
    except (ProviderError, ValueError) as exc:
        if added is not None:
            await request.app[SUPERVISOR_CALL_KEY]("remove", {"id": added["id"]})
        else:
            _restore_direct_provider(request, name, previous)
        request.app[PROVIDERS_KEY].reset_client(name)
        return web.json_response(
            {
                "error": "provider_unreachable",
                "message": _sanitize(str(exc)),
                "provider": name,
                "base_url": base_url or None,
            },
            status=503,
        )

    return web.json_response(
        {
            "provider": {
                "name": name,
                "label": _label(name),
                "kind": "brokered" if spec.api_key else "direct",
                "base_url": base_url if not spec.api_key else None,
                "status": "connected",
            },
            "models": [m.model_dump() for m in models],
        },
        status=201,
    )


def _restore_direct_provider(request: web.Request, name: str, previous: object) -> None:
    direct = dict(request.app[SETTINGS_KEY].load().get("direct_providers") or {})
    if previous is None:
        direct.pop(name, None)
    else:
        direct[name] = previous
    request.app[SETTINGS_KEY].save({"direct_providers": direct})


# ── DELETE ───────────────────────────────────────────────────────────────


async def handle_remove_provider(request: web.Request) -> web.Response:
    """Remove a provider.

    For a direct provider the settings entry is dropped; for a brokered
    one the supervisor's ``remove`` RPC tears down the broker process and
    deletes the vault entry. Returns 404 if the name doesn't match any
    configured provider.
    """
    name = request.match_info["name"]
    if name not in ProviderCatalog:
        return web.json_response({"error": f"Unknown provider: {name!r}"}, status=400)

    settings = request.app[SETTINGS_KEY].load()
    direct = dict(settings.get("direct_providers") or {})
    if name in direct:
        del direct[name]
        request.app[SETTINGS_KEY].save({"direct_providers": direct})
        request.app[PROVIDERS_KEY].reset_client(name)
        return web.json_response({"ok": True})

    try:
        connections = await _brokered_provider_connections(request.app[SUPERVISOR_CALL_KEY])
    except (FileNotFoundError, ConnectionRefusedError, OSError, SupervisorError) as exc:
        logger.warning("supervisor unreachable for provider remove lookup: %s", exc)
        return web.json_response(
            {"error": "Integrations service isn't running."},
            status=503,
        )
    target_slug = f"llm_{name}"
    for connection in connections:
        if connection.get("slug") == target_slug:
            try:
                await request.app[SUPERVISOR_CALL_KEY]("remove", {"id": connection.get("id")})
            except (FileNotFoundError, ConnectionRefusedError, OSError) as exc:
                logger.warning("supervisor unreachable for provider remove: %s", exc)
                return web.json_response(
                    {"error": "Integrations service isn't running."},
                    status=503,
                )
            except SupervisorError as exc:
                return web.json_response({"error": _sanitize(exc.message)}, status=400)
            request.app[PROVIDERS_KEY].reset_client(name)
            return web.json_response({"ok": True})

    return web.json_response({"error": f"Provider {name!r} is not configured"}, status=404)


# ── PATCH ────────────────────────────────────────────────────────────────


class _UpdateProviderBody(BaseModel):
    """Schema for ``PATCH /api/providers/{name}``."""

    model_config = ConfigDict(extra="forbid")

    base_url: str | None = None
    api_key: str | None = None


async def handle_update_provider(request: web.Request) -> web.Response:
    """Update an existing provider's connection details.

    For a direct provider, rewrites its ``settings.direct_providers``
    entry (and validates the new URL). For a brokered one, the supervisor
    transactionally replaces its credentials and process while retaining the
    previous connection on failure. Either way the cache is dropped and a
    probe is run; the response shape matches ``POST /api/providers``.
    """
    name = request.match_info["name"]
    if name not in ProviderCatalog:
        return web.json_response({"error": f"Unknown provider: {name!r}"}, status=400)
    if not provider_available(name, request.app[SETTINGS_KEY].load()):
        return _turned_off_error(name)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Invalid JSON"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "Request body must be a JSON object"}, status=400)
    try:
        spec = _UpdateProviderBody(**body)
    except ValidationError as exc:
        logger.warning("invalid PATCH /api/providers body: %s", exc)
        return web.json_response({"error": "Unknown or invalid field"}, status=400)

    settings = request.app[SETTINGS_KEY].load()
    direct = dict(settings.get("direct_providers") or {})

    if name in direct:
        # Direct kind — update the base_url.
        if _takes_no_key(name) and spec.api_key:
            return _keyless_error(name)
        if not spec.base_url:
            return web.json_response(
                {"error": "base_url is required to update a direct provider"},
                status=400,
            )
        try:
            base_url = ProviderCatalog[name].check_url(spec.base_url)
            validate_base_url(base_url)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        direct[name] = {"base_url": base_url}
        request.app[SETTINGS_KEY].save({"direct_providers": direct})
        kind = "direct"
        stored_base_url: str | None = base_url
    else:
        # Brokered kind — must currently exist as an llm_<name> integration.
        try:
            connections = await _brokered_provider_connections(request.app[SUPERVISOR_CALL_KEY])
        except (FileNotFoundError, ConnectionRefusedError, OSError, SupervisorError) as exc:
            logger.warning("supervisor unreachable for provider update lookup: %s", exc)
            return web.json_response(
                {"error": "Integrations service isn't running."},
                status=503,
            )
        target_slug = f"llm_{name}"
        existing = next(
            (connection for connection in connections if connection.get("slug") == target_slug),
            None,
        )
        if existing is None:
            return web.json_response(
                {"error": f"Provider {name!r} is not configured"},
                status=404,
            )
        if not spec.api_key:
            return web.json_response(
                {"error": "api_key is required to update a brokered provider"},
                status=400,
            )
        auth_blob: dict[str, str] = {"api_key": spec.api_key}
        if spec.base_url:
            auth_blob["base_url"] = spec.base_url
        # Credential replacement is transactional in the supervisor. If the
        # replacement broker cannot start, the prior encrypted credentials
        # and live broker are restored before this request fails.
        try:
            await request.app[SUPERVISOR_CALL_KEY]("reconnect", {
                "id": existing.get("id"),
                "kind": "model_provider",
                "auth_blob": auth_blob,
            })
        except (FileNotFoundError, ConnectionRefusedError, OSError) as exc:
            logger.warning("supervisor unreachable for provider update: %s", exc)
            return web.json_response(
                {"error": "Integrations service isn't running."},
                status=503,
            )
        except SupervisorError as exc:
            return web.json_response({"error": _sanitize(exc.message)}, status=400)
        kind = "brokered"
        stored_base_url = None

    request.app[PROVIDERS_KEY].reset_client(name)
    try:
        models = await request.app[PROVIDERS_KEY].get_client(name).list_models()
    except (ProviderError, ValueError) as exc:
        return web.json_response(
            {
                "error": "provider_unreachable",
                "message": _sanitize(str(exc)),
                "provider": name,
            },
            status=503,
        )

    return web.json_response({
        "provider": {
            "name": name,
            "label": _label(name),
            "kind": kind,
            "base_url": stored_base_url,
            "status": "connected",
        },
        "models": [m.model_dump() for m in models],
    })


def register_provider_routes(
    app: web.Application,
    *,
    supervisor: SupervisorCall,
) -> None:
    """Register provider API routes."""
    app[SUPERVISOR_CALL_KEY] = supervisor
    app.router.add_route("GET", "/api/providers", handle_list_providers)
    app.router.add_route("GET", "/api/providers/catalog", handle_provider_catalog)
    app.router.add_route("POST", "/api/providers", handle_add_provider)
    app.router.add_route("PATCH", "/api/providers/{name}", handle_update_provider)
    app.router.add_route("DELETE", "/api/providers/{name}", handle_remove_provider)
