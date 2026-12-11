"""Google API service construction."""

from __future__ import annotations

from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def build_service(name: str, version: str, creds: Credentials) -> Any:
    """Build a Google API service from the bundled discovery document."""
    return build(name, version, credentials=creds, cache_discovery=False)
