"""Prepare calls for the utility models: vision, compaction and titles.

Each utility model has its own provider and model in settings, separate from
any agent profile.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple

from providers import ModelInfo, ProviderClient, find_model
from settings import SettingsReader

UtilityModel = Literal["vision", "compaction", "title"]


@dataclass(frozen=True)
class _UtilitySettings:
    """The settings keys one utility model reads, and its output limit."""

    provider_key: str
    model_key: str
    options_key: str
    think_key: str
    output_cap: int
    lowest_thinking: bool = False


_SETTINGS: dict[UtilityModel, _UtilitySettings] = {
    "vision": _UtilitySettings("vision_provider", "vision_model", "vision_options", "vision_think", 2048),
    "compaction": _UtilitySettings("compaction_provider", "compaction_model", "compaction_options", "compaction_think", 8192),
    "title": _UtilitySettings("title_provider", "title_model", "title_options", "title_think", 50, lowest_thinking=True),
}

OUTPUT_CAPS: dict[UtilityModel, int] = {name: spec.output_cap for name, spec in _SETTINGS.items()}


class UtilityCall(NamedTuple):
    """Everything one utility-model request needs."""

    client: ProviderClient
    model: str
    options: dict[str, Any]
    think: bool
    model_info: ModelInfo | None


def configured_model(utility: UtilityModel, settings: SettingsReader) -> str | None:
    """Return the model *utility* uses, or None when its provider or model is unset in *settings*."""
    spec = _SETTINGS[utility]
    current = settings.load()
    model = current.get(spec.model_key) or ""
    return model if model and current.get(spec.provider_key) else None


async def prepare_utility_call(
    utility: UtilityModel,
    settings: SettingsReader,
    get_client: Callable[[str], ProviderClient],
) -> UtilityCall | None:
    """Return the request for *utility*, or None when it has no model set.

    Sampling values are never invented: leaving them out lets the model use
    its own defaults.

    Args:
        utility: Which utility model to call.
        settings: The user's settings, which name the provider, model and options.
        get_client: Returns the client for a connected provider by name.
    """
    model = configured_model(utility, settings)
    if model is None:
        return None
    spec = _SETTINGS[utility]
    current = settings.load()
    provider_name = current[spec.provider_key]
    options: dict[str, Any] = dict(current.get(spec.options_key) or {})
    think = bool(current.get(spec.think_key))

    client = get_client(provider_name)
    model_info = await find_model(client, model)
    if model_info is None:
        if options.get("num_predict") is None and options.get("max_tokens") is None:
            options["num_predict"] = spec.output_cap
        return UtilityCall(client, model, options, think, None)
    if spec.lowest_thinking and not think and model_info.request_thinks(options, think=False):
        think = True
        lowest = model_info.lowest_thinking_level()
        if model_info.thinking_control and lowest:
            options[model_info.thinking_control] = lowest
    capped = model_info.with_output_cap(options, spec.output_cap, think=think)
    return UtilityCall(client, model, capped, think, model_info)

