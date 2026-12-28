from __future__ import annotations

import fnmatch
import json
import logging
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Self, TypedDict, Unpack

from pydantic import BaseModel, Field

from ._types import RequestFormat

logger = logging.getLogger(__name__)

_CATALOG_PATH = Path(__file__).with_name("model_catalog.json")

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
    "anthropic_messages": ["num_predict", "max_iterations", "compaction_threshold"],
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
_MIN_THINKING_BUDGET_OUTPUT_TOKENS = 2048

_THINKING_LEVEL_OPTIONS = ("reasoning_effort", "thinking_budget")

THINKING_BUDGETS = {
    "minimal": 1024,
    "standard": 8192,
    "extended": 32_000,
}

_DEFAULT_THINKING_BUDGET = "standard"

_LOCAL_CONTROLS = {"context_window", "max_iterations", "compaction_threshold"}
_SAMPLING_CONTROLS = ("temperature", "top_p", "top_k", "repeat_penalty")
_NO_SAMPLING_FAMILY = "claude"

OPTION_CONTROLS = {
    "temperature": "temperature",
    "top_k": "top_k",
    "top_p": "top_p",
    "repeat_penalty": "repeat_penalty",
    "num_ctx": "context_window",
    "num_predict": "num_predict",
    "reasoning_effort": "reasoning_effort",
    "thinking_budget": "thinking_budget",
}

_THINKING_EXCLUDED_CONTROLS: dict[RequestFormat, tuple[str, ...]] = {
    "openai_responses": ("temperature", "top_p"),
}

_UNSET_THINKING_OFF_FORMATS: frozenset[RequestFormat] = frozenset({"anthropic_messages", "ollama"})

_NON_THINKING_LEVELS = frozenset({"none"})

_THINKING_LEVEL_ORDER = ("none", "minimal", "low", "medium", "standard", "high", "extended", "xhigh", "max")

ThinkingWhenUnset = Literal["off", "default", "automatic"]


class _ModelDetails(TypedDict, total=False):
    display_name: str | None
    parameter_size: str | None
    quantization_level: str | None
    family: str | None
    wire_api: str | None
    capabilities: list[str]
    is_cloud: bool


class ModelInfo(BaseModel):
    """Metadata for an available model, returned by list_models()."""

    name: str
    display_name: str | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    default_output_tokens: int | None = None
    supports_images: bool = False
    supports_thinking: bool = False
    input_price: float | None = None
    output_price: float | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None
    family: str | None = None
    wire_api: str | None = None
    request_format: RequestFormat
    inference_controls: list[str] | None = None
    thinking_control: str | None = None
    thinking_levels: list[str] | None = None
    thinking_default: str | None = None
    thinking_required: bool = False
    thinking_when_unset: ThinkingWhenUnset | None = None
    thinking_excluded_controls: list[str] | None = None
    capabilities: list[str] = Field(default_factory=list)
    is_cloud: bool = False

    @classmethod
    def from_listing(
        cls,
        name: str,
        request_format: RequestFormat,
        discovered: Mapping[str, Any],
        **fields: Unpack[_ModelDetails],
    ) -> Self:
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
        context_window = count("context_window")
        controls = inference_controls(
            request_format,
            supports_thinking,
            control,
            model_id=name,
            supported_parameters=discovered.get("supported_parameters"),
            context_window=context_window,
            is_cloud=fields.get("is_cloud", False),
        )
        max_output_tokens = count("max_output_tokens")
        known_default = _thinking_default(name, control, levels, discovered.get("thinking_default"))
        return cls(
            name=name,
            context_window=context_window,
            max_output_tokens=max_output_tokens,
            default_output_tokens=_default_output_tokens(request_format, max_output_tokens),
            supports_images=bool(value("supports_images")),
            supports_thinking=supports_thinking,
            input_price=discovered.get("input_price"),
            output_price=discovered.get("output_price"),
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
            **fields,
        )

    def request_settings(self, options: Mapping[str, Any], *, think: bool) -> tuple[bool, dict[str, Any]]:
        thinks = self.thinking_required or (think and self.supports_thinking)
        settings = {
            key: value
            for key, value in options.items()
            if value is not None
            and key not in _THINKING_LEVEL_OPTIONS
            and (control := OPTION_CONTROLS.get(key)) is not None
            and request_control_supported(self, control, think=thinks)
        }
        level = request_thinking_level(self, options, think=thinks)
        if level and self.thinking_control and request_control_supported(self, self.thinking_control):
            settings[self.thinking_control] = level
        context_window = self.run_context_window(settings.get("num_ctx"))
        if context_window and request_control_supported(self, "context_window"):
            settings["num_ctx"] = context_window
        max_output = self._request_max_output(
            settings.pop("num_predict", None), has_thinking_budget="thinking_budget" in settings,
        )
        if max_output is not None:
            settings["num_predict"] = max_output
        return thinks, settings

    def _request_max_output(self, chosen: int | None, *, has_thinking_budget: bool) -> int | None:
        if chosen is not None and chosen < 1 and self.request_format != "ollama":
            chosen = None
        max_output = self.default_output_tokens if chosen is None else chosen
        if max_output is None:
            return None
        if has_thinking_budget:
            max_output = max(max_output, _MIN_THINKING_BUDGET_OUTPUT_TOKENS)
        return min(max_output, self.max_output_tokens) if self.max_output_tokens else max_output

    def run_context_window(self, chosen: int | None) -> int | None:
        if chosen and request_control_supported(self, "context_window"):
            return chosen
        return self.context_window

    def request_thinks(self, options: Mapping[str, Any], *, think: bool) -> bool:
        """Return whether this model will think for one request."""
        if not self.supports_thinking:
            return False
        thinks = self.thinking_required or think
        level = request_thinking_level(self, options, think=thinks)
        if level is not None:
            return level not in _NON_THINKING_LEVELS
        return thinks or self.thinking_when_unset in ("default", "automatic")

    def lowest_thinking_level(self) -> str | None:
        ranked = [level for level in self.thinking_levels or () if level in _THINKING_LEVEL_ORDER]
        return min(ranked, key=_THINKING_LEVEL_ORDER.index, default=None)


def model_slug(model_id: str) -> str:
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
    context_window: int | None = None,
    is_cloud: bool = False,
) -> list[str]:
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
    if model_id and _NO_SAMPLING_FAMILY in model_slug(model_id).lower():
        controls = [control for control in controls if control not in _SAMPLING_CONTROLS]
    if context_window is None:
        if "context_window" not in controls:
            controls.append("context_window")
    elif is_cloud:
        controls = [control for control in controls if control != "context_window"]
    return controls


def request_control_supported(
    model: ModelInfo,
    control: str,
    *,
    think: bool = False,
) -> bool:
    if think and control in (model.thinking_excluded_controls or ()):
        return False
    return model.inference_controls is None or control in model.inference_controls


def reasoning_efforts(model_id: str) -> list[str]:
    efforts = fallback_metadata(model_id).get("reasoning_efforts")
    if isinstance(efforts, list) and all(isinstance(effort, str) for effort in efforts):
        return efforts
    return ["low", "medium", "high"]


def thinking_configuration(
    request_format: RequestFormat,
    model_id: str,
    supports_thinking: bool,
) -> tuple[str | None, list[str] | None, bool]:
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
    if discovered is not None:
        return discovered
    return fallback_metadata(model_id).get(field)


def _price_per_million(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        per_token = float(value)
    except ValueError:
        return None
    if per_token < 0 or per_token != per_token:
        return None
    return round(per_token * 1_000_000, 6)


def discovered_metadata(raw: object) -> dict[str, Any]:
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

    context_window = first("context_window", "context_length", "max_input_tokens", "max_model_len")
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

    pricing = first("pricing")
    if isinstance(pricing, dict):
        for key, field in (("prompt", "input_price"), ("completion", "output_price")):
            price = _price_per_million(pricing.get(key))
            if price is not None:
                result[field] = price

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




def _default_output_tokens(request_format: RequestFormat, max_output_tokens: int | None) -> int | None:
    if request_format != "anthropic_messages":
        return None
    return max_output_tokens or _UNKNOWN_MESSAGES_OUTPUT_TOKENS
