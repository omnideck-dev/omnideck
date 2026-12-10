"""Prepare calls for the utility models: vision, compaction and titles.

Each utility model has its own provider and model in settings, separate from
any agent profile.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple

from providers import ProviderClient, ModelInfo, accepted_options, find_model, level_thinks, lowest_thinking_level, with_output_cap
from settings import SettingsReader

UtilityModel = Literal["vision", "compaction", "title"]


@dataclass(frozen=True)
class _UtilitySettings:
    """The settings keys one utility model reads, and its output limit."""

    provider_key: str
    model_key: str
    options_key: str | None
    think_key: str | None
    output_cap: int
    lowest_thinking: bool = False


_SETTINGS: dict[UtilityModel, _UtilitySettings] = {
    "vision": _UtilitySettings("vision_provider", "vision_model", "vision_options", "vision_think", 512),
    "compaction": _UtilitySettings("compaction_provider", "compaction_model", "compaction_options", "compaction_think", 8192),
    "title": _UtilitySettings("title_provider", "title_model", None, None, 50, lowest_thinking=True),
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

    Options and thinking are limited to what the model accepts. Sampling
    values are never invented: leaving them out lets the model use its own
    defaults.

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
    options: dict[str, Any] = dict(current.get(spec.options_key) or {}) if spec.options_key else {}
    think = bool(current.get(spec.think_key)) if spec.think_key else False

    client = get_client(provider_name)
    model_info = await find_model(client, model)
    capped = True
    if spec.lowest_thinking and model_info is not None and model_info.thinking_when_unset not in (None, "off"):
        think = True
        control = model_info.thinking_control
        lowest = lowest_thinking_level(model_info) if control else None
        if control and lowest:
            options[control] = lowest
        capped = lowest is not None and not level_thinks(lowest)
    accepted = accepted_options(model_info, options, think=think)
    if capped:
        accepted = with_output_cap(accepted, model_info, spec.output_cap)
    return UtilityCall(client, model, accepted, think, model_info)

