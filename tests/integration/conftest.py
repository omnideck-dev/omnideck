"""Integration test fixtures."""

import os

import pytest

from tests.integration.integrations.fixtures.fake_email import certificate_file


@pytest.fixture
def omnideck_url() -> str:
    """Opt-in fixture for tests that require a separately running app."""
    value = os.environ.get("OMNIDECK_URL")
    if not value:
        pytest.skip("OMNIDECK_URL not set")
    return value


@pytest.fixture
def trust_fake_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate_file()))
