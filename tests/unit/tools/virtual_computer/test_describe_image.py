"""Tests for the describe_image tool."""

import base64

import pytest

from tools import make_describe_image_tool

from tests.unit.tools.vision_support import VisionProvider, vision_model

pytestmark = [pytest.mark.unit]


@pytest.mark.asyncio()
async def test_describe_image_file_not_found(tmp_path):
    describe_image = make_describe_image_tool(vision_model(tmp_path, VisionProvider()))
    result = await describe_image(str(tmp_path / "missing.png"))
    assert "not found" in result


@pytest.mark.asyncio()
async def test_describe_image_unsupported_type(tmp_path):
    (tmp_path / "doc.pdf").write_bytes(b"fake pdf")
    describe_image = make_describe_image_tool(vision_model(tmp_path, VisionProvider()))
    result = await describe_image(str(tmp_path / "doc.pdf"))
    assert "Unsupported" in result


@pytest.mark.asyncio()
async def test_describe_image_success(tmp_path):
    (tmp_path / "test.png").write_bytes(b"fake png data")
    provider = VisionProvider("A test image showing a cat.")
    describe_image = make_describe_image_tool(vision_model(tmp_path, provider))

    result = await describe_image(str(tmp_path / "test.png"), "What is in this image?")

    assert result == "A test image showing a cat."
    assert provider.prompts == ["What is in this image?"]
    assert provider.images == [base64.b64encode(b"fake png data").decode("ascii")]
