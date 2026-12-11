"""Metadata-first model capability resolution shared by all providers.

Provider APIs remain authoritative. The declarative ``model_metadata.json``
catalog fills only fields an API omitted, keeping model-family knowledge in a
single reviewable file that can be refreshed without editing provider logic.
"""

from __future__ import annotations

import fnmatch
import json
import logging
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, TypedDict, Unpack

from ._types import ModelInfo, RequestFormat, ThinkingWhenUnset

logger = logging.getLogger(__name__)

_CATALOG_PATH = Path(__file__).with_name("model_metadata.json")

_COMMON_CONTROLS = [
    "temperature",
    "top_p",
    "num_predict",
    "max_iterations",
    "compaction_threshold",
]

_FORMAT_CONTROLS: dict[RequestFormat, list[str]] = {
    "ollama": [*_COMMON_CONTROLS, "top_k", "repeat_penalty", "context_window"],
    "openai_responses": _COMMON_CONTROLS,
    "openai_chat": _COMMON_CONTROLS,
    "anthropic_messages": [*_COMMON_CONTROLS, "top_k"],
}

_LISTED_ONLY_CONTROLS: dict[RequestFormat, list[str]] = {
    "openai_chat": ["top_k", "repeat_penalty"],
}

_PARAMETER_CONTROLS = {
    "temperature": "temperature",
    "top_k": "top_k",
    "top_p": "top_p",
    "repeat_penalty": "repeat_penalty",
    "repetition_penalty": "repeat_penalty",
    "max_tokens": "num_predict",
    "max_completion_tokens": "num_predict",
    "max_output_tokens": "num_predict",
    "reasoning": "reasoning_effort",
    "reasoning_effort": "reasoning_effort",
    "thinking": "think",
    "thinking_budget": "thinking_budget",
}

_UNKNOWN_MESSAGES_OUTPUT_TOKENS = 16_384
_UNKNOWN_CONTEXT_WINDOW = 8192

THINKING_BUDGETS = {
    "minimal": 1024,
    "standard": 8192,
    "extended": 32_000,
}

_DEFAULT_THINKING_BUDGET = "standard"

_LOCAL_CONTROLS = {"context_window", "max_iterations", "compaction_threshold"}
_SAMPLING_CONTROLS = ("temperature", "top_p", "top_k", "repeat_penalty")

OPTION_CONTROLS = {
    "temperature": "temperature",
    "top_k": "top_k",
    "top_p": "top_p",
    "repeat_penalty": "repeat_penalty",
    "num_ctx": "context_window",
    "num_predict": "num_predict",
    "max_tokens": "num_predict",
    "reasoning_effort": "reasoning_effort",
    "thinking_budget": "thinking_budget",
}

_THINKING_EXCLUDED_CONTROLS: dict[RequestFormat, tuple[str, ...]] = {
    "openai_responses": ("temperature", "top_p"),
    "anthropic_messages": ("temperature", "top_k"),
}

_UNSET_THINKING_OFF_FORMATS: frozenset[RequestFormat] = frozenset({"anthropic_messages", "ollama"})

_NON_THINKING_LEVELS = frozenset({"none"})

_THINKING_LEVEL_ORDER = ("none", "minimal", "low", "medium", "standard", "high", "extended", "xhigh", "max")


def model_slug(model_id: str) -> str:
    """Strip a gateway provider qualifier and OpenAI's Bedrock prefix."""
    slug = model_id.rsplit("/", 1)[-1]
    return slug.removeprefix("openai.")


@lru_cache(maxsize=1)
def _catalog_entries() -> tuple[dict[str, Any], ...]:
    try:
        payload = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
        entries = payload.get("models", [])
        if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
            raise ValueError("models must be a list of objects")
        return tuple(entries)
    except (OSError, json.JSONDecodeError, ValueError):
        logger.exception("Could not load model metadata catalog at %s", _CATALOG_PATH)
        return ()


def fallback_metadata(model_id: str) -> dict[str, Any]:
    """Return catalog metadata for *model_id*, or an empty dict if unknown."""
    slug = model_slug(model_id).lower()
    for entry in _catalog_entries():
        patterns = entry.get("patterns")
        if isinstance(patterns, list) and any(
            isinstance(pattern, str) and fnmatch.fnmatchcase(slug, pattern.lower())
            for pattern in patterns
        ):
            return {key: value for key, value in entry.items() if key != "patterns"}
    return {}


def inference_controls(
    request_format: RequestFormat,
    supports_thinking: bool,
    thinking_control: str | None = None,
    *,
    model_id: str | None = None,
    supported_parameters: list[str] | None = None,
) -> list[str]:
    """Return controls accepted by one model in one request format.

    A provider's parameter list is authoritative. The catalog removes controls
    only when the provider did not say which parameters the model accepts.
    """
    controls = list(_FORMAT_CONTROLS[request_format])
    if supports_thinking:
        controls.append("think")
        if thinking_control == "reasoning_effort":
            controls.append("reasoning_effort")
        elif thinking_control == "thinking_budget":
            controls.append("thinking_budget")

    if supported_parameters is not None:
        controls.extend(_LISTED_ONLY_CONTROLS.get(request_format, []))
        discovered_controls = {
            control
            for parameter in supported_parameters
            if (control := _PARAMETER_CONTROLS.get(parameter)) is not None
        }
        if supports_thinking:
            discovered_controls.update(
                control for control in controls
                if control in {"think", thinking_control}
            )
        controls = [
            control for control in controls
            if control in _LOCAL_CONTROLS or control in discovered_controls
        ]

    elif model_id:
        unsupported = fallback_metadata(model_id).get("unsupported_controls", [])
        if isinstance(unsupported, list):
            controls = [control for control in controls if control not in unsupported]
    return controls


def request_control_supported(
    model: ModelInfo,
    control: str,
    *,
    think: bool = False,
) -> bool:
    """Return whether a request may safely include one optional control.

    Runtime model discovery normally removes invalid options before provider
    invocation. This last-mile check protects direct adapter callers.
    """
    if think and control in (model.thinking_excluded_controls or ()):
        return False
    return model.inference_controls is None or control in model.inference_controls


def accepted_options(
    model: ModelInfo | None,
    options: Mapping[str, Any],
    *,
    think: bool,
) -> dict[str, Any]:
    """Return the options *model* accepts, dropping any it would refuse.

    Without model details every set option is kept. With them, an option is
    dropped when the model does not accept it, refuses it while thinking, or
    names a thinking level the model does not have. When the model refuses a
    group of options together, the first one set in the group is kept.
    """
    accepted = {key: value for key, value in options.items() if value is not None}
    if model is None:
        return accepted
    accepted = {
        key: value
        for key, value in accepted.items()
        if (control := OPTION_CONTROLS.get(key)) is not None
        and request_control_supported(model, control, think=think)
    }
    levels = model.thinking_levels
    if levels and accepted.get("reasoning_effort") not in (None, *levels):
        accepted.pop("reasoning_effort")
    for group in model.exclusive_controls or ():
        present = [key for control in group for key in accepted if OPTION_CONTROLS[key] == control]
        for key in present[1:]:
            accepted.pop(key)
    return accepted


def run_context_window(model: ModelInfo | None, chosen: int | None) -> int | None:
    """Return the context size one run of *model* uses.

    A size the user chose wins when the model lets the user set one.
    Otherwise the model runs at its full context window.
    """
    if chosen and (model is None or request_control_supported(model, "context_window")):
        return chosen
    return model.context_window if model else None


def planned_context_window(model: ModelInfo | None, chosen: int | None) -> int:
    """Return the context size to plan a request around, guessing when the size is unknown."""
    return run_context_window(model, chosen) or _UNKNOWN_CONTEXT_WINDOW


def request_sampling(
    model: ModelInfo,
    options: Mapping[str, Any],
    *,
    think: bool,
) -> dict[str, Any]:
    """Return the sampling values one request may send to this model."""
    accepted = accepted_options(model, options, think=think)
    return {key: accepted[key] for key in _SAMPLING_CONTROLS if key in accepted}


def with_output_cap(
    options: Mapping[str, Any],
    model: ModelInfo | None,
    cap: int,
    *,
    think: bool,
) -> dict[str, Any]:
    """Limit output to the model's maximum, defaulting to *cap* when unset and the request does not think."""
    capped = dict(options)
    model_cap = model.max_output_tokens if model else None
    for key in ("num_predict", "max_tokens"):
        if model_cap and isinstance(capped.get(key), (int, float)):
            capped[key] = min(capped[key], model_cap)
    if "num_predict" in capped or "max_tokens" in capped:
        return capped
    if model is None or not request_thinks(model, capped, think=think):
        capped["num_predict"] = min(cap, model_cap) if model_cap else cap
    return capped


def request_thinks(model: ModelInfo, options: Mapping[str, Any], *, think: bool) -> bool:
    """Return whether *model* will think for one request."""
    if not model.supports_thinking:
        return False
    thinks = model.thinking_required or think
    level = request_thinking_level(model, options, think=thinks)
    if level is not None:
        return level not in _NON_THINKING_LEVELS
    return thinks or model.thinking_when_unset in ("default", "automatic")


def lowest_thinking_level(model: ModelInfo) -> str | None:
    ranked = [level for level in model.thinking_levels or () if level in _THINKING_LEVEL_ORDER]
    return min(ranked, key=_THINKING_LEVEL_ORDER.index, default=None)


def reasoning_efforts(model_id: str) -> list[str]:
    """Return catalog reasoning levels, with a conservative generic fallback."""
    efforts = fallback_metadata(model_id).get("reasoning_efforts")
    if isinstance(efforts, list) and all(isinstance(effort, str) for effort in efforts):
        return efforts
    return ["low", "medium", "high"]


def thinking_configuration(
    request_format: RequestFormat,
    model_id: str,
    supports_thinking: bool,
) -> tuple[str | None, list[str] | None, bool]:
    """Return how thinking is set for a model, its levels, and whether it is required.

    The request format determines how a selected level is encoded. Model
    metadata can narrow the available values or make thinking mandatory.
    """
    if not supports_thinking:
        return None, None, False

    meta = fallback_metadata(model_id)
    explicit_control = meta.get("thinking_control")
    explicit_levels = meta.get("thinking_levels")
    if (
        explicit_control in {"reasoning_effort", "thinking_budget"}
        and isinstance(explicit_levels, list)
        and all(isinstance(level, str) for level in explicit_levels)
    ):
        return explicit_control, explicit_levels, bool(meta.get("thinking_required", False))
    if request_format in {"openai_responses", "openai_chat"}:
        levels = reasoning_efforts(model_id)
        return "reasoning_effort", levels, bool(meta.get("thinking_required", False))
    if request_format == "anthropic_messages":
        return "thinking_budget", list(THINKING_BUDGETS), bool(
            meta.get("thinking_required", False),
        )
    return None, None, bool(meta.get("thinking_required", False))


def _thinking_default(
    model_id: str,
    control: str | None,
    levels: list[str] | None,
    listed_default: object,
) -> str | None:
    known = levels or ()
    configured = fallback_metadata(model_id).get("thinking_default")
    for candidate in (listed_default, configured):
        if isinstance(candidate, str) and candidate in known:
            return candidate
    if control == "thinking_budget" and _DEFAULT_THINKING_BUDGET in known:
        return _DEFAULT_THINKING_BUDGET
    return None


def thinking_when_unset(
    request_format: RequestFormat,
    *,
    supports_thinking: bool,
    required: bool,
    levels: list[str] | None,
    known_default: str | None,
) -> ThinkingWhenUnset | None:
    """Return what a model does when a request names no thinking level.

    "off" means it does not think. "default" means it thinks at its known
    default level, or simply thinks when it has no levels. "automatic" means it
    thinks at a level the provider picks and the model details do not name.
    """
    if not supports_thinking:
        return None
    if not required and request_format in _UNSET_THINKING_OFF_FORMATS:
        return "off"
    return "default" if known_default or not levels else "automatic"


def request_thinking_level(
    model: ModelInfo,
    options: Mapping[str, Any],
    *,
    think: bool,
) -> str | None:
    """Return the thinking level one request names, or None to leave it out."""
    chosen = options.get(model.thinking_control) if model.thinking_control else None
    if think and chosen in (model.thinking_levels or ()):
        return chosen
    if think or model.thinking_when_unset == "default":
        return model.thinking_default
    return None


def metadata_value(model_id: str, field: str, discovered: object = None) -> object:
    """Prefer a provider-discovered value, then consult the fallback catalog."""
    if discovered is not None:
        return discovered
    return fallback_metadata(model_id).get(field)


def discovered_metadata(raw: object) -> dict[str, Any]:
    """Normalize common fields returned by model-list metadata APIs.

    This intentionally recognizes only explicit values. Missing fields are
    left absent so callers can fill them from the fallback catalog.
    """
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump()
    if not isinstance(raw, dict):
        return {}

    nested = raw.get("metadata")
    sources = [raw, nested] if isinstance(nested, dict) else [raw]
    result: dict[str, Any] = {}

    def first(*keys: str) -> object:
        for source in sources:
            for key in keys:
                value = source.get(key)
                if value is not None:
                    return value
        return None

    context_window = first("context_window", "context_length", "max_input_tokens")
    if isinstance(context_window, int) and not isinstance(context_window, bool) and context_window > 0:
        result["context_window"] = context_window
    max_output_tokens = first("max_output_tokens", "max_completion_tokens", "max_tokens")
    if isinstance(max_output_tokens, int) and not isinstance(max_output_tokens, bool) and max_output_tokens > 0:
        result["max_output_tokens"] = max_output_tokens

    modalities = first("input_modalities", "modalities")
    supports_images = first("supports_images", "vision")
    if isinstance(supports_images, bool):
        result["supports_images"] = supports_images
    elif isinstance(modalities, list):
        result["supports_images"] = "image" in modalities or "vision" in modalities

    supports_thinking = first("supports_thinking", "thinking")
    if isinstance(supports_thinking, bool):
        result["supports_thinking"] = supports_thinking
    supported_parameters = first("supported_parameters")
    if isinstance(supported_parameters, list) and all(
        isinstance(value, str) for value in supported_parameters
    ):
        result["supported_parameters"] = supported_parameters
    if "supports_thinking" not in result and isinstance(supported_parameters, list):
        result["supports_thinking"] = any(
            value in supported_parameters
            for value in ("reasoning", "reasoning_effort", "thinking", "thinking_budget")
        )

    levels = first("thinking_levels", "reasoning_efforts")
    if isinstance(levels, list) and all(isinstance(level, str) for level in levels):
        result["thinking_levels"] = levels
    thinking_required = first("thinking_required")
    if isinstance(thinking_required, bool):
        result["thinking_required"] = thinking_required

    capabilities = first("capabilities")
    if isinstance(capabilities, dict):
        def capability_supported(value: object) -> bool:
            if isinstance(value, bool):
                return value
            return isinstance(value, dict) and value.get("supported") is True

        image_input = capabilities.get("image_input")
        if image_input is not None:
            result["supports_images"] = capability_supported(image_input)

        thinking = capabilities.get("thinking")
        if thinking is not None:
            result["supports_thinking"] = capability_supported(thinking)

        effort = capabilities.get("effort")
        thinking_types = thinking.get("types") if isinstance(thinking, dict) else None
        adaptive = thinking_types.get("adaptive") if isinstance(thinking_types, dict) else None
        disabled = thinking_types.get("disabled") if isinstance(thinking_types, dict) else None
        if disabled is not None:
            result["thinking_required"] = not capability_supported(disabled)
        if isinstance(effort, dict) and capability_supported(effort) and capability_supported(adaptive):
            result["thinking_control"] = "reasoning_effort"
            effort_levels = [
                level
                for level in ("low", "medium", "high", "xhigh", "max")
                if capability_supported(effort.get(level))
            ]
            result["thinking_levels"] = effort_levels or ["low", "medium", "high"]
    return result


class _ModelDetails(TypedDict, total=False):
    display_name: str | None
    parameter_size: str | None
    quantization_level: str | None
    family: str | None
    wire_api: str | None
    capabilities: list[str]
    is_cloud: bool


def build_model_info(
    name: str,
    request_format: RequestFormat,
    discovered: Mapping[str, Any],
    **fields: Unpack[_ModelDetails],
) -> ModelInfo:
    """Merge what a provider says about one model with the catalog.

    Anything the provider states wins. The catalog fills only the fields the
    provider left out. *fields* carries provider-only details such as a
    display name.
    """
    def value(field: str) -> object:
        return metadata_value(name, field, discovered.get(field))

    def count(field: str) -> int | None:
        found = value(field)
        return found if isinstance(found, int) and not isinstance(found, bool) else None

    supports_thinking = bool(value("supports_thinking"))
    control, levels, required = thinking_configuration(request_format, name, supports_thinking)
    if supports_thinking:
        control = discovered.get("thinking_control") or control
        levels = discovered.get("thinking_levels") or levels
        required = bool(discovered.get("thinking_required", required))
    controls = inference_controls(
        request_format,
        supports_thinking,
        control,
        model_id=name,
        supported_parameters=discovered.get("supported_parameters"),
    )
    if fields.get("is_cloud"):
        controls = [control for control in controls if control != "context_window"]
    max_output_tokens = count("max_output_tokens")
    known_default = _thinking_default(name, control, levels, discovered.get("thinking_default"))
    return ModelInfo(
        name=name,
        context_window=count("context_window"),
        max_output_tokens=max_output_tokens,
        default_output_tokens=_default_output_tokens(request_format, max_output_tokens),
        supports_images=bool(value("supports_images")),
        supports_thinking=supports_thinking,
        request_format=request_format,
        inference_controls=controls,
        thinking_control=control,
        thinking_levels=levels,
        thinking_default=known_default,
        thinking_required=required,
        thinking_when_unset=thinking_when_unset(
            request_format,
            supports_thinking=supports_thinking,
            required=required,
            levels=levels,
            known_default=known_default,
        ),
        thinking_excluded_controls=[
            excluded for excluded in _THINKING_EXCLUDED_CONTROLS.get(request_format, ()) if excluded in controls
        ],
        exclusive_controls=_exclusive_controls(name, controls),
        **fields,
    )


def _default_output_tokens(request_format: RequestFormat, max_output_tokens: int | None) -> int | None:
    if request_format != "anthropic_messages":
        return None
    return max_output_tokens or _UNKNOWN_MESSAGES_OUTPUT_TOKENS


def _exclusive_controls(model_id: str, controls: list[str]) -> list[list[str]]:
    groups = fallback_metadata(model_id).get("exclusive_controls")
    if not isinstance(groups, list):
        return []
    return [
        [control for control in group if control in controls]
        for group in groups
        if isinstance(group, list)
        and all(isinstance(control, str) for control in group)
        and sum(control in controls for control in group) > 1
    ]
