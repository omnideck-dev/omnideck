"""Talk to the services that provide LLMs: shared types, model details, and request rules.

The format APIs live in ``providers.apis`` and the provider list in
``providers.catalog``, so importing these types does not load any provider SDK.
"""

from ._client import FormatApi, ModelLister, ProviderClient
from ._model_lookup import find_model
from ._model_metadata import accepted_options, build_model_info, with_output_cap
from ._runtime_stats import LLMRuntimeStats, llm_runtime_stats
from ._types import (
    ChatDelta,
    ChatMessage,
    ChatResponse,
    ModelInfo,
    ProviderError,
    RequestFormat,
    TokenUsage,
    ToolCall,
    ToolCallFunction,
)

__all__ = [
    "ChatDelta",
    "ChatMessage",
    "ChatResponse",
    "FormatApi",
    "LLMRuntimeStats",
    "ModelInfo",
    "ModelLister",
    "ProviderClient",
    "ProviderError",
    "RequestFormat",
    "TokenUsage",
    "ToolCall",
    "ToolCallFunction",
    "accepted_options",
    "build_model_info",
    "find_model",
    "llm_runtime_stats",
    "with_output_cap",
]
