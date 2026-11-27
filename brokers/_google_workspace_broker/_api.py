"""Google API service construction with an optional API root override."""

from __future__ import annotations

import json
from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build, build_from_document
from googleapiclient.discovery_cache import get_static_doc


def build_service(name: str, version: str, creds: Credentials, api_root_url: str | None) -> Any:
    """Build a Google API service, sending every request to ``api_root_url`` when given.

    The override replaces the discovery document's root, so regular calls and
    media uploads both use it. Without one, the document's Google host is used.
    """
    if api_root_url is None:
        return build(name, version, credentials=creds, cache_discovery=False)
    document = get_static_doc(name, version)
    if document is None:
        raise ValueError(f"no bundled discovery document for {name} {version}")
    service = json.loads(document)
    service["rootUrl"] = api_root_url.rstrip("/") + "/"
    return build_from_document(service, credentials=creds)
