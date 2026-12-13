"""Talk to the services that provide LLMs: shared types, model details, request formats and the provider catalog."""

from ._apis import ChatCompletionsApi, MessagesApi, OllamaApi, ResponsesApi
from ._catalog import (
    ConnectedProviders,
    FakeClient,
    FieldRule,
    Provider,
    ProviderCatalog,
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
    "ConnectedProviders",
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
    "ProviderError",
    "ProviderSource",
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
    "provider_available",
    "run_context_window",
    "with_output_cap",
]
