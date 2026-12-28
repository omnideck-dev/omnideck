"""HTTP route handlers for the agent profile API."""

from __future__ import annotations

import json
import logging
from typing import Any

from aiohttp import web

from agents import AgentProfile
from browser import EMPTY_BROWSER_PROFILE_ID, BrowserProfileStore
from server._brokering import SUPERVISOR_CALL_KEY, SupervisorCall
from server._browser_runtime import BROWSER_RUNTIME_KEY
from server._integration_selections import save_selection_record
from server._stores import PROFILES_KEY, ROUTINE_STORE_KEY, SETTINGS_KEY
from skills import grants_restricted_tool_category, strip_reserved_skills

logger = logging.getLogger(__name__)


def _default_agent_id(request: web.Request) -> str:
    default_id = request.app[SETTINGS_KEY].load().get("default_agent")
    return default_id if isinstance(default_id, str) else "omnideck"


def _normalize_browser_settings(body: dict[str, Any], profiles: BrowserProfileStore) -> None:
    body["skills"] = strip_reserved_skills(body.get("skills", []))
    if grants_restricted_tool_category(body.get("tool_categories", [])):
        raise ValueError("Browser access is configured on the agent")
    profile_id = body.get("browser_profile_id")
    if profile_id not in (None, EMPTY_BROWSER_PROFILE_ID):
        profiles.get(str(profile_id))


async def handle_list_profiles(request: web.Request) -> web.Response:
    """Return agent profiles.

    By default only enabled profiles are returned. Pass
    ``?include_disabled=true`` to include disabled profiles (used by the
    profile management UI).
    """
    include_disabled = request.query.get("include_disabled", "").lower() == "true"
    profiles = request.app[PROFILES_KEY].list(include_disabled=include_disabled)
    return web.json_response([p.model_dump() for p in profiles])


async def handle_get_profile(request: web.Request) -> web.Response:
    """Return a single agent profile by ID."""
    profile_id = request.match_info["id"]
    profile = request.app[PROFILES_KEY].get(profile_id)
    if profile is None:
        return web.json_response({"error": f"Profile '{profile_id}' not found"}, status=404)
    return web.json_response(profile.model_dump())


async def handle_create_profile(request: web.Request) -> web.Response:
    """Create a new agent profile."""
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Invalid JSON"}, status=400)
    try:
        _normalize_browser_settings(body, request.app[BROWSER_RUNTIME_KEY].profiles)
        profile = AgentProfile.model_validate(body)
        saved = await save_selection_record(request, profile, request.app[PROFILES_KEY].save)
        return web.json_response(saved.model_dump(), status=201)
    except ValueError as exc:
        logger.warning("Failed to create profile: %s", exc)
        return web.json_response({"error": str(exc)}, status=400)


async def handle_update_profile(request: web.Request) -> web.Response:
    """Update an existing agent profile.

    Refuses to set ``enabled: false`` on the profile currently configured
    as the system-wide default agent — that would leave the system with
    no fallback. The caller must change the default first.
    """
    profile_id = request.match_info["id"]
    existing = request.app[PROFILES_KEY].get(profile_id)
    if existing is None:
        return web.json_response({"error": f"Profile '{profile_id}' not found"}, status=404)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return web.json_response({"error": "Invalid JSON"}, status=400)

    # Block disabling the currently-set default agent.
    if body.get("enabled") is False and _default_agent_id(request) == profile_id:
        return web.json_response(
            {
                "error": "default_agent_cannot_be_disabled",
                "message": (
                    "This profile is currently set as the default agent. "
                    "Change the default in Settings → System before disabling it."
                ),
            },
            status=400,
        )

    try:
        body["id"] = profile_id
        _normalize_browser_settings(body, request.app[BROWSER_RUNTIME_KEY].profiles)
        profile = AgentProfile.model_validate(body)
        saved = await save_selection_record(request, profile, request.app[PROFILES_KEY].save)
        return web.json_response(saved.model_dump())
    except ValueError as exc:
        logger.warning("Failed to update profile '%s': %s", profile_id, exc)
        return web.json_response({"error": str(exc)}, status=400)


async def handle_delete_profile(request: web.Request) -> web.Response:
    """Delete an agent profile. Returns 409 if tasks reference it."""
    profile_id = request.match_info["id"]
    profile = request.app[PROFILES_KEY].get(profile_id)
    if profile is None:
        return web.json_response({"error": f"Profile '{profile_id}' not found"}, status=404)

    if _default_agent_id(request) == profile_id:
        return web.json_response(
            {
                "error": "default_agent_cannot_be_deleted",
                "message": (
                    "This profile is currently set as the default agent. "
                    "Change the default in Settings → System before deleting it."
                ),
            },
            status=409,
        )

    # Check for task usage
    usage = _get_profile_usage(request, profile_id)
    if usage:
        logger.warning(
            "Refused delete of profile '%s': in use by %d task(s)",
            profile_id,
            len(usage),
        )
        return web.json_response(
            {
                "error": "Profile is in use by tasks",
                "usage": usage,
            },
            status=409,
        )

    try:
        request.app[PROFILES_KEY].delete(profile_id)
        return web.Response(status=204)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def handle_duplicate_profile(request: web.Request) -> web.Response:
    """Duplicate an agent profile."""
    profile_id = request.match_info["id"]
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        body = {}
    new_name = body.get("name")
    try:
        clone = request.app[PROFILES_KEY].duplicate(profile_id, new_name)
        return web.json_response(clone.model_dump(), status=201)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=404)


async def handle_profile_usage(request: web.Request) -> web.Response:
    """Return routines/tasks that reference this profile."""
    profile_id = request.match_info["id"]
    if request.app[PROFILES_KEY].get(profile_id) is None:
        return web.json_response({"error": f"Profile '{profile_id}' not found"}, status=404)
    usage = _get_profile_usage(request, profile_id)
    return web.json_response({"usage": usage})


def _get_profile_usage(request: web.Request, profile_id: str) -> list[dict[str, Any]]:
    """Find routines/tasks referencing a profile."""
    store = request.app[ROUTINE_STORE_KEY]
    usage: list[dict[str, Any]] = []
    for routine in store.list_routines():
        tasks = store.list_tasks(routine.id)
        for task in tasks:
            if getattr(task, "agent_profile", None) == profile_id:
                usage.append(
                    {
                        "routine_id": routine.id,
                        "routine_description": routine.description,
                        "task_id": task.id,
                        "task_description": task.description,
                    }
                )
    return usage


async def handle_list_agents(request: web.Request) -> web.Response:
    """Return agent profile IDs and the default agent."""
    profiles = request.app[PROFILES_KEY].list()
    return web.json_response(
        {
            "agents": [p.id for p in profiles],
            "default": _default_agent_id(request),
        }
    )


def register_profile_routes(app: web.Application, *, supervisor: SupervisorCall) -> None:
    """Register all profile API routes."""
    app[SUPERVISOR_CALL_KEY] = supervisor
    app.router.add_route("GET", "/api/agents", handle_list_agents)
    app.router.add_route("GET", "/api/profiles", handle_list_profiles)
    app.router.add_route("POST", "/api/profiles", handle_create_profile)
    app.router.add_route("GET", "/api/profiles/{id}", handle_get_profile)
    app.router.add_route("PUT", "/api/profiles/{id}", handle_update_profile)
    app.router.add_route("DELETE", "/api/profiles/{id}", handle_delete_profile)
    app.router.add_route("POST", "/api/profiles/{id}/duplicate", handle_duplicate_profile)
    app.router.add_route("GET", "/api/profiles/{id}/usage", handle_profile_usage)
