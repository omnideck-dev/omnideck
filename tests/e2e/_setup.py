"""Auto-completes the setup wizard before the e2e suite runs.

Registered as a pytest plugin from the root conftest. The autouse session
fixture runs once and drives the wizard UI so the rest of the suite has
a usable app to test against.

The suite is expected to run on a fresh container (via `just e2e`). If
the container already has setup_complete=true, the fixture fails the
session loudly — silently no-op'ing would let wizard post-condition
tests pass without actually exercising the wizard.
"""

import json
import os

import pytest
from playwright.sync_api import expect

from tests.e2e._fake_server import fake_llm_server

BASE_URL = os.environ.get("OMNIDECK_URL", "http://localhost:8080")

_STALE_DESKTOP_LAYOUT = {
    "version": 4,
    "layout": {
        "tabGroups": {
            "left": {
                "viewIds": ["destination:conversation", "destination:settings"],
                "activeViewId": "destination:conversation",
            },
            "right": {"viewIds": [], "activeViewId": None},
        },
        "views": [
            {
                "id": "destination:conversation",
                "type": "conversation",
                "label": "Chat",
                "identity": {
                    "navigationTarget": {
                        "kind": "chat",
                        "conversationId": "conversation-from-an-earlier-install",
                    },
                },
            },
            {
                "id": "destination:settings",
                "type": "settings",
                "label": "Settings",
                "identity": {"navigationTarget": {"kind": "settings"}},
            },
        ],
        "floatingViews": [],
        "focusedTabGroupId": "left",
        "focusedFloatingViewId": None,
        "splitRatio": 50,
        "fullscreenViewId": None,
    },
}


@pytest.fixture(scope="session")
def wizard_choices():
    """Records the model names picked by the wizard so tests can assert
    they were persisted correctly."""
    return {}


def _pick_model(page, name_fragment):
    """Find and click a model in the ModelPicker whose name contains
    *name_fragment*. Returns the full model name."""
    items = page.get_by_test_id("model-item")
    items.first.wait_for(state="visible", timeout=15_000)
    count = items.count()
    for i in range(count):
        item = items.nth(i)
        name = item.get_attribute("data-model-name")
        if name and name_fragment.lower() in name.lower():
            item.click()
            return name
    # Fallback: pick the first item
    name = items.first.get_attribute("data-model-name")
    items.first.click()
    return name


@pytest.fixture(scope="session")
def fake_llm_url():
    """The ``/v1`` URL of this worker's scripted fake model server."""
    with fake_llm_server() as url:
        yield url


@pytest.fixture(scope="session")
def first_run_page(browser, wizard_choices, fake_llm_url):
    """Drive the setup wizard once and keep its page open on the first desktop.

    Before setup, the browser holds a saved layout from an earlier install
    that points at a conversation this server never had. Connects the fake
    model server as the OpenAI-compatible provider, then picks kimi (cloud)
    as main model and qwen3.5 (cloud) as vision model.
    Records the chosen names in wizard_choices so post-condition tests can
    verify persistence.
    """
    context = browser.new_context(base_url=BASE_URL)
    page = context.new_page()

    settings = page.request.get("/api/settings").json()
    if settings.get("setup_complete"):
        page.close()
        context.close()
        pytest.fail(
            "e2e suite requires a fresh container — setup_complete is already true. "
            "Run via `just e2e` (spawns a throwaway container with empty state) "
            "instead of pointing at an already-initialized container."
        )

    page.goto("/")
    page.evaluate(
        "layout => localStorage.setItem('omnideck_desktop_window_v1', layout)",
        json.dumps(_STALE_DESKTOP_LAYOUT),
    )

    # Step 0: Welcome. Matched by role — the seeded welcome conversation puts the
    # same words in a sidebar item, which a plain text match would also pick up.
    page.get_by_role("heading", name="Welcome to omnideck").wait_for(
        state="visible", timeout=10_000
    )
    page.get_by_role("button", name="Get Started").click()

    page.get_by_text("Choose your LLM provider").wait_for(state="visible")
    compat = page.get_by_text("OpenAI-compatible", exact=True)
    expect(page.get_by_text("Ollama", exact=True)).to_be_visible()
    expect(page.get_by_text("Tailscale Aperture")).to_have_count(0)
    compat.click()
    page.locator("#compat-url").fill(fake_llm_url)
    page.get_by_role("button", name="Connect").click()

    # Step 2: Main Model
    page.get_by_role("heading", name="Choose your main model").wait_for(state="visible", timeout=15_000)
    wizard_choices["main_model"] = _pick_model(page, "kimi-k2.5")
    page.get_by_role("button", name="Continue").click()

    # Step 3: Vision Model. The picker's placeholder repeats the heading
    # text, so match by role to keep the locator unambiguous.
    page.get_by_role("heading", name="Choose a vision model").wait_for(state="visible")
    wizard_choices["vision_model"] = _pick_model(page, "qwen3.5:cloud")
    page.get_by_role("button", name="Continue").click()

    # Step 4: Ready
    page.get_by_text("You're all set").wait_for(state="visible")
    page.get_by_role("button", name="Start Chatting").click()
    page.get_by_role("heading", name="Welcome to omnideck").wait_for(state="hidden")

    # Wait for settings to persist before closing — the wizard's async
    # save can still be in-flight when the UI dismisses.
    page.wait_for_function(
        """async () => {
            const r = await fetch('/api/settings');
            const s = await r.json();
            return s.setup_complete === true;
        }""",
        timeout=10_000,
    )

    yield page
    page.close()
    context.close()


@pytest.fixture(scope="session", autouse=True)
def _complete_setup_wizard(first_run_page):
    return first_run_page
