from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from conversations import generate_conversation_title
from providers import (
    ChatMessage,
    ChatResponse,
    ModelInfo,
    RequestFormat,
)
from settings import SettingsFile

from tests.provider_clients import ListsNoModels, client_for, provider_client

pytestmark = pytest.mark.unit


class _TitleApi(ListsNoModels):
    request_format: RequestFormat = "openai_responses"

    def __init__(self, *models: ModelInfo) -> None:
        self.models = list(models)
        self.requests: list[dict[str, Any]] = []

    async def list_models(self) -> list[ModelInfo]:
        return list(self.models)

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.requests.append(kwargs)
        return ChatResponse(message=ChatMessage(content="Model Aware Defaults"))


async def test_title_generation_uses_native_sampling_with_small_output_cap(tmp_path):
    api = _TitleApi(ModelInfo(
        name="openai.gpt-5.6-luna", request_format="openai_responses",
        max_output_tokens=128_000,
        inference_controls=["temperature", "top_p", "num_predict"],
    ))
    settings = SettingsFile(tmp_path)
    settings.save({"title_provider": "aperture", "title_model": "openai.gpt-5.6-luna"})
    asked: list[str] = []

    title = await generate_conversation_title(
        "Fix specialized model defaults", settings=settings,
        get_client=lambda name: asked.append(name) or provider_client(api),
    )

    assert title == "Model Aware Defaults"
    assert asked == ["aperture"]
    [request] = api.requests
    assert request["options"] == {"num_predict": 50}
    assert request["model_info"].name == "openai.gpt-5.6-luna"


class _MessagesStream:
    def __init__(self, requests: list[dict[str, Any]], kwargs: dict[str, Any]) -> None:
        requests.append(kwargs)

    async def __aenter__(self) -> "_MessagesStream":
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False

    async def get_final_message(self) -> SimpleNamespace:
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text="A Title")],
            usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            stop_reason="end_turn",
        )


async def _title_request(
    tmp_path, provider: str, model: str, listed: dict[str, Any] | None = None,
    title_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    requests: list[dict[str, Any]] = []
    sdk = AsyncMock()
    sdk.models.list.return_value = SimpleNamespace(
        data=[SimpleNamespace(id=model, model_dump=lambda: {"id": model, **(listed or {})})],
    )
    sdk.messages = SimpleNamespace(stream=lambda **kwargs: _MessagesStream(requests, kwargs))
    sdk.responses.create.side_effect = lambda **kwargs: requests.append(kwargs) or SimpleNamespace(
        output=[], status="completed", usage=None,
    )
    settings = SettingsFile(tmp_path)
    settings.save({"title_provider": provider, "title_model": model, **(title_settings or {})})

    with patch("anthropic.AsyncAnthropic", return_value=sdk), patch("openai.AsyncOpenAI", return_value=sdk):
        await generate_conversation_title(
            "Plan a trip", settings=settings, get_client=lambda name: client_for(tmp_path, name),
        )

    [request] = requests
    return request


async def test_opus_5_5_title_thinks_at_its_lowest_level_with_its_default_output_limit(tmp_path):
    request = await _title_request(tmp_path, "anthropic", "claude-opus-5-5")

    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "low"}
    assert request["max_tokens"] == 128_000


async def test_gpt_5_6_title_turns_reasoning_off_and_keeps_the_small_cap(tmp_path):
    request = await _title_request(tmp_path, "openai", "gpt-5.6")

    assert request["reasoning"]["effort"] == "none"
    assert request["max_output_tokens"] == 50


@pytest.mark.parametrize(("model", "effort", "output_cap"), [
    ("gpt-5", "minimal", None),
    ("gpt-5.1", "none", 50),
    ("gpt-5.2", "none", 50),
    ("gpt-5.3-codex", "low", None),
    ("gpt-5.5", "none", 50),
])
async def test_gpt_5_title_sends_the_lowest_level_the_model_lists(tmp_path, model, effort, output_cap):
    request = await _title_request(tmp_path, "openai", model)

    assert request["reasoning"]["effort"] == effort
    assert request.get("max_output_tokens") == output_cap


async def test_sonnet_4_5_title_does_not_think_and_keeps_the_small_cap(tmp_path):
    request = await _title_request(tmp_path, "anthropic", "claude-sonnet-4-5")

    assert "thinking" not in request
    assert request["max_tokens"] == 50


async def test_title_picks_the_lowest_level_when_the_provider_lists_levels_out_of_order(tmp_path):
    request = await _title_request(
        tmp_path, "openai", "gpt-5.6", {"thinking_levels": ["high", "medium", "low"]},
    )

    assert request["reasoning"]["effort"] == "low"
    assert "max_output_tokens" not in request


async def test_sonnet_4_5_title_thinks_at_a_set_budget_with_room_for_the_answer(tmp_path):
    request = await _title_request(
        tmp_path, "anthropic", "claude-sonnet-4-5",
        title_settings={"title_think": True, "title_options": {"thinking_budget": "minimal"}},
    )

    assert request["max_tokens"] == 64_000
    assert request["thinking"] == {"type": "enabled", "budget_tokens": 1024}


async def test_title_sends_a_set_max_output(tmp_path):
    request = await _title_request(
        tmp_path, "anthropic", "claude-sonnet-4-5", title_settings={"title_options": {"num_predict": 400}},
    )

    assert request["max_tokens"] == 400


@pytest.mark.parametrize(("model_limit", "title_options", "sent"), [
    (32, {}, 32),
    (1024, {"num_predict": 4096}, 1024),
])
async def test_title_output_never_exceeds_the_limit_the_provider_lists(tmp_path, model_limit, title_options, sent):
    request = await _title_request(
        tmp_path, "anthropic", "claude-sonnet-4-5", {"max_output_tokens": model_limit},
        title_settings={"title_options": title_options},
    )

    assert request["max_tokens"] == sent
