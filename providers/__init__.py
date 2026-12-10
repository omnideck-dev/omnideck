"""Talk to the services that provide LLMs: shared types, model details, request formats and the provider catalog."""

from ._apis import ChatCompletionsApi, MessagesApi, OllamaApi, ResponsesApi
from ._catalog import (
    FakeClient,
    FieldRule,
    Provider,
    ProviderCatalog,
    ProviderClients,
    ProviderSource,
    available_providers,
    connect,
    get_provider,
    normalize_base_url,
    provider_available,
)
from ._client import FormatApi, ModelLister, ProviderClient
from ._model_lookup import find_model
from ._model_metadata import (
    accepted_options,
    build_model_info,
    lowest_thinking_level,
    planned_context_window,
    run_context_window,
    with_output_cap,
)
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
    "ChatCompletionsApi",
    "ChatDelta",
    "ChatMessage",
    "ChatResponse",
    "FakeClient",
    "FieldRule",
    "FormatApi",
    "MessagesApi",
    "ModelInfo",
    "ModelLister",
    "OllamaApi",
    "Provider",
    "ProviderCatalog",
    "ProviderClient",
    "ProviderClients",
    "ProviderSource",
    "ProviderError",
    "RequestFormat",
    "ResponsesApi",
    "TokenUsage",
    "ToolCall",
    "ToolCallFunction",
    "accepted_options",
    "available_providers",
    "build_model_info",
    "connect",
    "find_model",
    "get_provider",
    "lowest_thinking_level",
    "normalize_base_url",
    "planned_context_window",
    "provider_available",
    "run_context_window",
    "with_output_cap",
]
