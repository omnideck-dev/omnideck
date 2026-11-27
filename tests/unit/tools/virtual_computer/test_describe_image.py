"""Tests for the describe_image tool."""

from unittest.mock import patch

import pytest

from tools import describe_image

pytestmark = [pytest.mark.unit]


async def _fake_vision_generate(prompt, image_base64, *, media_type="image/png"):
    return "A test image showing a cat."


@pytest.mark.asyncio()
async def test_describe_image_file_not_found(tmp_path):
    """Return error for missing files."""
    target = str(tmp_path / "missing.png")
    result = await describe_image(target)
    assert "not found" in result


@pytest.mark.asyncio()
async def test_describe_image_unsupported_type(tmp_path):
    """Return error for non-image file types."""
    (tmp_path / "doc.pdf").write_bytes(b"fake pdf")
    target = str(tmp_path / "doc.pdf")
    result = await describe_image(target)
    assert "Unsupported" in result


@pytest.mark.asyncio()
async def test_describe_image_success(tmp_path):
    """Verify a successful vision model call returns the response text."""
    (tmp_path / "test.png").write_bytes(b"fake png data")
    target = str(tmp_path / "test.png")

    with patch("providers.vision_generate", _fake_vision_generate):
        result = await describe_image(target, "What is in this image?")
        assert result == "A test image showing a cat."
