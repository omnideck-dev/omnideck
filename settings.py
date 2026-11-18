"""Application settings — runtime user state persisted as JSON.

Unlike ``config`` (static YAML shipped with the app), settings are
mutable state that the user changes at runtime (e.g. via the setup
wizard or the settings page).
"""

import copy
import json
import logging
import os
import re
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from config import load_config

logger = logging.getLogger(__name__)

_SETTINGS_FILE = "settings.json"

# The starting shape of settings.json. This is *not* a runtime fallback layer:
# load_settings() returns whatever is on disk verbatim. Instead, _DEFAULTS gets
# baked into the file the first time save_settings() runs (see save_settings),
# so a fresh install's settings.json is born with every key here. Adding a key
# here only affects new installs — existing installs need a migration to write
# the new key onto their already-persisted file.
#
# Settings use flat, prefixed keys so PUT updates can be shallow partial merges.
# Dictionary values such as *_options are replaced atomically.
_DEFAULTS: dict[str, Any] = {
    "setup_complete": False,
    "default_agent": "omnideck",
    # Direct-connect providers: {name: {"base_url": "..."}}. Brokered
    # providers (with API keys) live in the integrations vault, not here.
    "direct_providers": {},
    "vision_provider": "",
    "vision_model": "",
    "vision_think": False,
    # Empty means provider/model-native defaults. Specialized runtime helpers
    # add only the small output ceiling appropriate to the role.
    "vision_options": {},
    "compaction_provider": "",
    "compaction_model": "",
    "compaction_options": {},
    "title_provider": "",
    "title_model": "",
    "custom_apps_enabled": False,
    "custom_tools_enabled": False,
    "goals_enabled": False,
    "aperture_enabled": False,
    # Custom App shown as Home; None keeps Chat as Home.
    "home_app_slug": None,
    # Install updates without being asked. Only the desktop application acts on
    # these two — it reads them while Omnideck is running, applies an update the
    # next time Omnideck is opened, and never during a session. Running Omnideck
    # from the command line ignores both: there is no installer to act on them,
    # and updating is done by the command line tool instead.
    "software_updates_automatic": True,
    # Say something when a newer version appears. Turning this off does not stop
    # updates; it moves them somewhere quieter, where the settings page is the
    # only place they are mentioned.
    "software_updates_notify": True,
}

_APP_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62})$")

# Metadata service IPs that must never be reachable via user-supplied URLs.
_BLOCKED_HOSTS = {"169.254.169.254", "fd00:ec2::254", "metadata.google.internal"}


def _validate_base_url(v: str) -> str:
    """Reject base URLs that aren't http/https or that target a blocked host."""
    parsed = urllib.parse.urlparse(v)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("base_url must use http or https scheme")
    if parsed.hostname in _BLOCKED_HOSTS:
        raise ValueError("base_url targets a blocked endpoint")
    return v


class SettingsUpdate(BaseModel):
    """Allowed fields for a settings PUT request.

    Using ``extra="forbid"`` ensures unknown keys are rejected before
    they can be persisted to settings.json.
    """

    model_config = ConfigDict(extra="forbid")

    setup_complete: bool | None = None
    default_agent: str | None = None
    direct_providers: dict[str, dict[str, Any]] | None = None
    vision_provider: str | None = None
    vision_model: str | None = None
    vision_think: bool | None = None
    vision_options: dict[str, Any] | None = None
    compaction_provider: str | None = None
    compaction_model: str | None = None
    compaction_options: dict[str, Any] | None = None
    title_provider: str | None = None
    title_model: str | None = None
    custom_apps_enabled: bool | None = None
    custom_tools_enabled: bool | None = None
    goals_enabled: bool | None = None
    aperture_enabled: bool | None = None
    home_app_slug: str | None = None
    software_updates_automatic: bool | None = None
    software_updates_notify: bool | None = None

    @field_validator("home_app_slug")
    @classmethod
    def _validate_home_app_slug(cls, value: str | None) -> str | None:
        if value is not None and not _APP_SLUG.fullmatch(value):
            raise ValueError("home_app_slug must be a lowercase app slug")
        return value

    @field_validator("direct_providers")
    @classmethod
    def _validate_direct_providers(
        cls, v: dict[str, dict[str, Any]] | None,
    ) -> dict[str, dict[str, Any]] | None:
        if not v:
            return v
        for name, entry in v.items():
            base_url = entry.get("base_url")
            if not base_url:
                raise ValueError(f"direct provider {name!r} has no base_url")
            _validate_base_url(base_url)
        return v


_cache: dict[str, tuple[tuple[str, int, int], dict[str, Any]]] = {}


def _settings_path() -> Path:
    cfg = load_config()
    return Path(cfg.settings.home_dir) / _SETTINGS_FILE


def load_settings() -> dict[str, Any]:
    """Return the settings dict.

    If settings.json exists, it's returned verbatim — keys absent from the
    file stay absent (no re-merge with _DEFAULTS). That's deliberate: the
    file is the source of truth, and missing-key gaps on old installs are
    closed by migrations, not by silently overlaying current defaults.

    Before the file has ever been written (a brand-new install, pre-wizard)
    this returns a copy of _DEFAULTS.
    """
    path = _settings_path()
    try:
        stat = path.stat()
    except FileNotFoundError:
        return dict(_DEFAULTS)
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _cache.get("settings")
    if cached is not None and cached[0] == key:
        return copy.deepcopy(cached[1])
    try:
        data = json.loads(path.read_text())
    except Exception:
        logger.warning("Failed to read settings file, using defaults")
        return dict(_DEFAULTS)
    _cache["settings"] = (key, data)
    return copy.deepcopy(data)


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    """Merge ``data`` into the current settings and write atomically to disk.

    On the very first call (no settings.json yet), ``load_settings()``
    returns a copy of ``_DEFAULTS``, so this write produces
    ``{**_DEFAULTS, **data}`` — i.e. the file is created already containing
    every default key. Later calls read the now-complete file and merge in
    ``data``, so it stays complete.
    """
    current = load_settings()
    current.update(data)
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic write: write to a temp file in the same directory, then rename.
    # This prevents a corrupt settings.json if the process is killed mid-write.
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, prefix=".settings_tmp_")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(current, indent=2))
        os.replace(tmp_path, path)
        _cache.pop("settings", None)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return current


def custom_apps_enabled() -> bool:
    """Return whether the user has enabled the experimental Custom Apps feature."""
    return load_settings().get("custom_apps_enabled", False) is True


def custom_tools_enabled() -> bool:
    """Return whether the user has enabled the experimental Custom Tools feature."""
    return load_settings().get("custom_tools_enabled", False) is True


def goals_enabled() -> bool:
    """Return whether the user has enabled experimental chat goals."""
    return load_settings().get("goals_enabled", False) is True


def aperture_enabled() -> bool:
    """Return whether the user has enabled the experimental Tailscale Aperture provider."""
    return load_settings().get("aperture_enabled", False) is True


__all__ = [
    "SettingsUpdate",
    "aperture_enabled",
    "custom_apps_enabled",
    "custom_tools_enabled",
    "goals_enabled",
    "load_settings",
    "save_settings",
]
