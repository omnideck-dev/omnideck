"""Run the Google Workspace broker with every Google API request sent to the fake server."""

import json
import os
import runpy

from googleapiclient import discovery_cache

_bundled_doc = discovery_cache.get_static_doc


def _fake_root_doc(name: str, version: str) -> str | None:
    document = _bundled_doc(name, version)
    if document is None:
        return None
    service = json.loads(document)
    service["rootUrl"] = os.environ["FAKE_GOOGLE_ROOT_URL"].rstrip("/") + "/"
    return json.dumps(service)


discovery_cache.get_static_doc = _fake_root_doc
runpy.run_module("brokers._google_workspace_broker", run_name="__main__", alter_sys=True)
