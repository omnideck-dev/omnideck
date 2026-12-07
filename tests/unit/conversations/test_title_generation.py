from unittest.mock import AsyncMock, MagicMock

import pytest

from conversations import generate_conversation_title
from providers import ChatMessage, ChatResponse, ModelInfo
from settings import SettingsFile

pytestmark = pytest.mark.unit


async def test_title_generation_uses_native_sampling_with_small_output_cap(tmp_path):
    client = MagicMock()
    client.list_models = AsyncMock(return_value=[ModelInfo(
        name="openai.gpt-5.6-luna", request_format="openai_responses",
        max_output_tokens=128_000,
        inference_controls=["temperature", "top_p", "num_predict"],
    )])
    client.chat = AsyncMock(return_value=ChatResponse(
        message=ChatMessage(content="Model Aware Defaults"),
    ))
    settings = SettingsFile(tmp_path)
    settings.save({"title_provider": "aperture", "title_model": "openai.gpt-5.6-luna"})
    get_client = MagicMock(return_value=client)

    title = await generate_conversation_title(
        "Fix specialized model defaults", settings=settings, get_client=get_client,
    )

    assert title == "Model Aware Defaults"
    get_client.assert_called_once_with("aperture")
    options = client.chat.await_args.kwargs["options"]
    assert options == {"num_predict": 50}
    assert "temperature" not in options
    assert client.chat.await_args.kwargs["model_info"].name == "openai.gpt-5.6-luna"
