"""Tests for the provider catalog."""

from __future__ import annotations

import pytest

from providers import ProviderCatalog

pytestmark = pytest.mark.unit


def test_check_url_keeps_url_for_provider_without_rule() -> None:
    assert ProviderCatalog["ollama"].check_url("http://localhost:11434/") == "http://localhost:11434/"


def test_catalog_cannot_be_changed() -> None:
    with pytest.raises(TypeError):
        ProviderCatalog["ollama"] = ProviderCatalog["openai"]
