"""Tailscale Aperture: model discovery and the gateway URL.

Aperture is a gateway that serves several request formats. Its ``/v1/models``
endpoint lists the models the current Tailscale identity may use, and each
entry names the request paths that model accepts. Each model gets the richest
request format Omnideck supports, keeping format choices out of the setup UX.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any

import aiohttp
from pydantic import BaseModel, ConfigDict, ValidationError

from providers import ModelInfo, ProviderClient, ProviderError, RequestFormat, build_model_info
from providers.apis import ChatCompletionsApi, MessagesApi, ResponsesApi

logger = logging.getLogger(__name__)

_DISCOVERY_CACHE_TTL = 300.0
_DISCOVERY_TIMEOUT = aiohttp.ClientTimeout(total=10)

# Request paths Aperture lists in ``supported_endpoints``, best first.
# Responses carries the richest reasoning controls, so it wins when a model
# accepts both OpenAI formats.
_ENDPOINT_FORMATS: tuple[tuple[str, RequestFormat], ...] = (
    ("/v1/responses", "openai_responses"),
    ("/v1/messages", "anthropic_messages"),
    ("/v1/chat/completions", "openai_chat"),
)

# Aperture serves Chat Completions when an upstream enables no other format,
# so an entry without endpoint information is treated the same way.
_DEFAULT_ENDPOINTS = ("/v1/chat/completions",)

_FORMAT_LABELS: dict[RequestFormat, str] = {
    "openai_responses": "Responses",
    "anthropic_messages": "Anthropic Messages",
    "openai_chat": "Chat Completions",
}


def normalize_aperture_url(value: str) -> str:
    """Return the gateway root, accepting common pasted URL variants.

    Raises:
        ValueError: The value is not an Aperture gateway root.
    """
    candidate = value.strip()
    if "://" not in candidate:
        candidate = f"http://{candidate}"
    parsed = urllib.parse.urlparse(candidate)
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("Enter a valid Aperture gateway URL")
    if parsed.username or parsed.password:
        raise ValueError("Enter an Aperture gateway URL without embedded credentials")
    path = parsed.path.rstrip("/")
    if any(path == prefix or path.startswith(f"{prefix}/") for prefix in ("/ui", "/v1", "/bedrock")):
        path = ""
    if path:
        raise ValueError("Enter the Aperture gateway root without /v1, /bedrock, or another path")
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))


def connect_aperture(gateway_url: str) -> ProviderClient:
    """Return a client that sends each model's requests in the format Aperture lists for it.

    Omnideck never sends a key to the gateway. Aperture identifies the caller
    by Tailscale identity.
    """
    root = gateway_url.rstrip("/")
    return ProviderClient(
        ApertureModels(root),
        {
            "openai_responses": ResponsesApi(base_url=f"{root}/v1", send_authorization=False),
            "anthropic_messages": MessagesApi(base_url=root, send_authorization=False),
            "openai_chat": ChatCompletionsApi(base_url=f"{root}/v1", send_authorization=False),
        },
    )


class _UpstreamInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Set on passthrough upstreams, which expect the caller's own API key.
    requires_client_auth: bool = False


class _EntryMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore")

    provider: _UpstreamInfo | None = None


class _ModelEntry(BaseModel):
    """One ``/v1/models`` entry: a model as served by one upstream."""

    model_config = ConfigDict(extra="ignore")

    id: str
    display_name: str | None = None
    supported_endpoints: list[str] | None = None
    context_window_tokens: int | None = None
    max_output_tokens: int | None = None
    metadata: _EntryMetadata | None = None


@dataclass(frozen=True)
class _ServedModel:
    request_format: RequestFormat
    display_name: str
    context_window: int | None
    max_output_tokens: int | None


class ApertureModels:
    """Discovers the models Tailscale Aperture exposes and the request format of each."""

    def __init__(self, gateway_url: str) -> None:
        self._gateway_url = gateway_url.rstrip("/")
        self._models: list[ModelInfo] | None = None
        self._discovered_at = 0.0
        self._discovery_lock = asyncio.Lock()

    async def list_models(self) -> list[ModelInfo]:
        """Discover models and request formats from Aperture, cached for five minutes."""
        await self._ensure_discovered()
        return list(self._models or [])

    def invalidate_model_cache(self) -> None:
        """Drop discovered models."""
        self._models = None
        self._discovered_at = 0.0

    async def _ensure_discovered(self) -> None:
        now = time.monotonic()
        if self._models is not None and now - self._discovered_at < _DISCOVERY_CACHE_TTL:
            return
        async with self._discovery_lock:
            now = time.monotonic()
            if self._models is not None and now - self._discovered_at < _DISCOVERY_CACHE_TTL:
                return
            entries = await self._fetch_models()
            served = _served_models(entries)
            if not served:
                endpoints = sorted({
                    endpoint
                    for entry in entries
                    for endpoint in entry.supported_endpoints or _DEFAULT_ENDPOINTS
                })
                detail = f" Advertised endpoints: {', '.join(endpoints)}." if endpoints else ""
                raise ProviderError(
                    "Aperture is reachable, but it did not return any models using an API format "
                    f"Omnideck supports.{detail}"
                )
            self._models = [_model_info(model, details) for model, details in served.items()]
            self._discovered_at = time.monotonic()

    async def _fetch_models(self) -> list[_ModelEntry]:
        try:
            async with aiohttp.ClientSession(timeout=_DISCOVERY_TIMEOUT) as session:
                payload = await self._get_json(session, "/v1/models")
        except ProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ProviderError(
                "Could not reach Aperture. Make sure Tailscale is connected and the gateway URL is reachable "
                "from Omnideck.",
                retryable=True,
                cause=exc,
            ) from exc

        entries = _model_entries(payload)
        if entries is None:
            raise ProviderError("Aperture returned an unexpected model catalog.")
        if not entries:
            raise ProviderError(
                "Aperture is reachable, but this Tailscale identity has no granted models. "
                "Check the gateway's model grants."
            )
        return entries

    async def _get_json(self, session: aiohttp.ClientSession, path: str) -> Any:
        async with session.get(f"{self._gateway_url}{path}") as response:
            body = await response.text()
            if response.status < 200 or response.status >= 300:
                if response.status == 403:
                    message = "Aperture denied this Tailscale identity. Check the gateway's model grants."
                else:
                    message = f"Aperture discovery failed at {path} with HTTP {response.status}."
                raise ProviderError(
                    message,
                    retryable=response.status in {408, 429, 500, 502, 503, 504},
                    status_code=response.status,
                )
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise ProviderError("Aperture returned an invalid discovery response.", cause=exc) from exc


def _model_entries(payload: Any) -> list[_ModelEntry] | None:
    """Parse ``/v1/models``, skipping malformed entries."""
    raw = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return None
    entries: list[_ModelEntry] = []
    for item in raw:
        try:
            entry = _ModelEntry.model_validate(item)
        except ValidationError:
            logger.warning("Skipping malformed Aperture model entry")
            continue
        if entry.id.strip():
            entries.append(entry)
    return entries


def _request_format(endpoints: set[str]) -> RequestFormat | None:
    for endpoint, request_format in _ENDPOINT_FORMATS:
        if endpoint in endpoints:
            return request_format
    return None


def _smallest_limit(values: list[int | None]) -> int | None:
    """Return the tightest positive limit, since any upstream may serve the request."""
    reported = [value for value in values if value is not None and value > 0]
    return min(reported) if reported else None


def _served_models(entries: list[_ModelEntry]) -> dict[str, _ServedModel]:
    """Merge entries that share a model id into one listing per model.

    The same model can be served by several upstreams. Requests send the bare
    id and Aperture picks the upstream, so each model is listed once with the
    formats any of its upstreams accept and the limits all of them can honor.
    """
    by_model: dict[str, list[_ModelEntry]] = {}
    for entry in entries:
        upstream = entry.metadata.provider if entry.metadata else None
        if upstream and upstream.requires_client_auth:
            # Omnideck never sends a key to the gateway, so these cannot work.
            continue
        by_model.setdefault(entry.id.strip(), []).append(entry)

    served_models: dict[str, _ServedModel] = {}
    for model, served in by_model.items():
        endpoints = {
            endpoint
            for entry in served
            for endpoint in (
                entry.supported_endpoints
                if entry.supported_endpoints is not None
                else _DEFAULT_ENDPOINTS
            )
        }
        request_format = _request_format(endpoints)
        if request_format is None:
            continue
        served_models[model] = _ServedModel(
            request_format=request_format,
            display_name=next((entry.display_name for entry in served if entry.display_name), model),
            context_window=_smallest_limit([entry.context_window_tokens for entry in served]),
            max_output_tokens=_smallest_limit([entry.max_output_tokens for entry in served]),
        )
    return served_models


def _model_info(model: str, served: _ServedModel) -> ModelInfo:
    # Aperture reports limits but not features, so thinking and image support
    # come from the known-model catalog.
    discovered: dict[str, int] = {}
    if served.context_window:
        discovered["context_window"] = served.context_window
    if served.max_output_tokens:
        discovered["max_output_tokens"] = served.max_output_tokens
    info = build_model_info(
        model,
        served.request_format,
        discovered,
        display_name=served.display_name,
        wire_api=_FORMAT_LABELS[served.request_format],
        is_cloud=True,
    )
    capabilities = [
        name
        for name, supported in (("vision", info.supports_images), ("thinking", info.supports_thinking))
        if supported
    ]
    return info.model_copy(update={"capabilities": capabilities})
