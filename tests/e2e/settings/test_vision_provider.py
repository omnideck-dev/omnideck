"""E2E tests: vision and compaction model settings."""

from playwright.sync_api import Page, expect

from tests.e2e.pages import SettingsPage


def test_vision_model_switch_resets_options(page: Page):
    """Choosing another vision model resets its options and thinking to auto."""
    original_model = page.request.get("/api/settings").json()["vision_model"]
    page.request.put("/api/settings", data={
        "vision_provider": "openai_compat",
        "vision_model": "kimi-k2.5:cloud",
        "vision_think": True,
        "vision_options": {"num_predict": 60000},
    })

    try:
        settings = SettingsPage(page).goto_system()
        settings.system.open_vision_advanced()
        expect(settings.system.vision_option("num_predict")).to_have_value("60000")

        with page.expect_response(
            lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT",
        ) as saved:
            settings.system.vision_model_picker.select("qwen3.5:cloud")
        assert saved.value.ok

        expect(settings.system.vision_option("num_predict")).to_have_value("")
        stored = page.request.get("/api/settings").json()
        assert stored["vision_model"] == "qwen3.5:cloud"
        assert stored["vision_think"] is False
        assert stored["vision_options"] == {}
    finally:
        page.request.put("/api/settings", data={
            "vision_provider": "openai_compat",
            "vision_model": original_model,
            "vision_think": False,
            "vision_options": {},
        })


def test_compaction_thinking_level_persists(page: Page):
    """Turning compaction thinking on and back off saves each choice."""
    original = page.request.get("/api/settings").json()
    page.request.put("/api/settings", data={
        "compaction_provider": "openai_compat",
        "compaction_model": "kimi-k2.5:cloud",
        "compaction_think": False,
        "compaction_options": {},
    })

    try:
        settings = SettingsPage(page).goto_system()
        settings.system.open_compaction_advanced()
        with page.expect_response(
            lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT",
        ) as saved:
            page.get_by_role("combobox", name="Compaction thinking level").click()
            page.locator('[role="option"][data-value="high"]').click()
        assert saved.value.ok
        stored = page.request.get("/api/settings").json()
        assert stored["compaction_think"] is True
        assert stored["compaction_options"]["reasoning_effort"] == "high"

        with page.expect_response(
            lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT",
        ) as turned_off:
            page.get_by_role("combobox", name="Compaction thinking level").click()
            page.get_by_role("option").first.click()
        assert turned_off.value.ok
        stored = page.request.get("/api/settings").json()
        assert stored["compaction_think"] is False
    finally:
        page.request.put("/api/settings", data={
            "compaction_provider": original["compaction_provider"],
            "compaction_model": original["compaction_model"],
            "compaction_think": False,
            "compaction_options": original["compaction_options"],
        })
