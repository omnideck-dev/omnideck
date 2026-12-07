"""Root conftest for the e2e suite.

Keeps only what pytest needs to discover here. Generic infrastructure
helpers live in `tests/e2e/_helpers.py`; the wizard auto-setup lives in
`tests/e2e/_setup.py` and is registered via the pytest_plugins hook below.
"""

import asyncio
import os
import threading
from concurrent.futures import Future

import pytest

from tests.e2e._api import ApiClient
from tests.integration.mcp_protocol.fixtures import authorization_server


def _use_worker_app() -> None:
    if "PYTEST_XDIST_WORKER" not in os.environ:
        return
    worker = int(os.environ["PYTEST_XDIST_WORKER"].removeprefix("gw"))
    for name in ("OMNIDECK_URL", "OMNIDECK_CONTAINER"):
        if name in os.environ:
            os.environ[name] = os.environ[name].split(",")[worker]


_use_worker_app()
BASE_URL = os.environ.get("OMNIDECK_URL", "http://localhost:8080")

# Auto-completes the setup wizard before any test runs. Lives in a
# sibling module so the autouse fixture's implementation isn't crammed
# into the root conftest.
pytest_plugins = ["tests.e2e._setup"]


# Fail fast while iterating. Playwright defaults to 30s for actions like
# click/scroll_into_view; with the in-process fake there's no model latency, so
# a locator that never resolves means a real failure — view it in seconds
# instead of hanging. Tests that need longer pass an explicit timeout.
DEFAULT_TIMEOUT_MS = 5_000


@pytest.fixture(scope="session")
def browser_context_args():
    """Configure the browser context for all e2e tests."""
    return {
        "base_url": BASE_URL,
        "extra_http_headers": {"X-Requested-With": "XMLHttpRequest"},
    }


@pytest.fixture(autouse=True)
def _fast_action_timeout(request: pytest.FixtureRequest) -> None:
    """Lower the action timeout without forcing API tests to create a page."""
    if "page" not in request.fixturenames:
        return
    page = request.getfixturevalue("page")
    page.set_default_timeout(DEFAULT_TIMEOUT_MS)


@pytest.fixture
def api_client() -> ApiClient:
    """Return an HTTP-only client for the running E2E application."""
    return ApiClient(BASE_URL)


@pytest.fixture
def remote_service():
    ready = Future()

    def worker():
        async def run():
            async with authorization_server() as state:
                state["mcp"] = True
                stopped = asyncio.Event()
                ready.set_result((state, asyncio.get_running_loop(), stopped))
                await stopped.wait()
        try:
            asyncio.run(run())
        except BaseException as exc:
            if not ready.done():
                ready.set_exception(exc)
            else:
                raise

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    state, loop, stopped = ready.result(timeout=10)
    try:
        yield state
    finally:
        loop.call_soon_threadsafe(stopped.set)
        thread.join(timeout=10)
        assert not thread.is_alive(), "MCP fixture failed to stop"
