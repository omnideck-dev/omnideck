"""Pytest configuration for test suite.

This file ensures that a local .env file is loaded before tests run so that
environment-variable-driven configuration works consistently in tests.
It also points the app home folder at a temp directory so tests never
read or write real app state.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from dotenv import load_dotenv

from settings import load_config

logger = logging.getLogger(__name__)


@pytest.fixture(scope="session", autouse=True)
def _load_env_for_tests() -> None:
    """Automatically load .env at the start of the test session."""
    env_path = Path(".env")
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)
        logger.info("Loaded environment from %s for tests", env_path)
    else:
        logger.info("No .env file found at %s; relying on process environment", env_path)


@pytest.fixture(autouse=True)
def _isolate_home_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("OMNIDECK_HOME_DIR", str(tmp_path))
    load_config.cache_clear()
    yield
    load_config.cache_clear()
