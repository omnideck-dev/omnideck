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
    provider_available,
)
from ._client import FormatApi, ModelLister, ProviderClient
from ._model_info import ModelInfo
from ._model_lookup import find_model
from ._types import (
    ChatDelta,
    ChatMessage,
    ChatResponse,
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
    "available_providers",
    "connect",
    "find_model",
    "provider_available",
]
