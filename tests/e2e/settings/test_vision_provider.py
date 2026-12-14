"""E2E tests: provider-aware visibility for vision advanced settings."""

from playwright.sync_api import Page, expect

from tests.e2e.pages import SettingsPage


def _set_vision_provider(page: Page, provider: str) -> None:
    """Switch which provider drives the vision advanced panel's field visibility."""
    page.request.put("/api/settings", data={"vision_provider": provider})


def test_vision_offers_context_window_and_max_output_but_no_sampling_fields(page: Page):
    """Vision shows context window and max output and none of the sampling fields."""
    _set_vision_provider(page, "ollama")
    settings = SettingsPage(page).goto_system()
    settings.system.open_vision_advanced()

    expect(settings.system.vision_option("num_predict")).to_be_visible()
    expect(settings.system.vision_option("num_ctx")).to_be_visible()
    for key in ("temperature", "top_k", "top_p"):
        expect(settings.system.vision_option(key)).not_to_be_attached()


def test_vision_model_switch_resets_options(page: Page):
    """Choosing another vision model resets its options and thinking to auto."""
    original_model = page.request.get("/api/settings").json()["vision_model"]
    page.request.put("/api/settings", data={
        "vision_provider": "anthropic",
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
            "vision_provider": "ollama",
            "vision_model": original_model,
            "vision_think": False,
            "vision_options": {},
        })


def test_ollama_vision_thinking_without_levels_is_off_or_on(page: Page):
    """An Ollama vision model with no named levels offers only Off and On and stores no level."""
    original_model = page.request.get("/api/settings").json()["vision_model"]
    page.request.put("/api/settings", data={
        "vision_provider": "ollama",
        "vision_model": "kimi-k2.5:cloud",
        "vision_think": False,
        "vision_options": {},
    })

    try:
        settings = SettingsPage(page).goto_system()
        settings.system.open_vision_advanced()
        expect(page.get_by_test_id("vision-thinking-level")).not_to_contain_text("Thinking Level")

        page.get_by_role("combobox", name="Vision thinking level").click()
        options = page.get_by_role("option")
        expect(options).to_have_count(2)
        assert [options.nth(i).get_attribute("data-value") for i in range(2)] == ["off", "on"]
        with page.expect_response(
            lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT",
        ) as saved:
            page.locator('[role="option"][data-value="on"]').click()
        assert saved.value.ok

        stored = page.request.get("/api/settings").json()
        assert stored["vision_think"] is True
        assert "reasoning_effort" not in stored["vision_options"]
    finally:
        page.request.put("/api/settings", data={
            "vision_provider": "ollama",
            "vision_model": original_model,
            "vision_think": False,
            "vision_options": {},
        })


def test_compaction_thinking_level_persists(page: Page):
    """Turning compaction thinking on and back off saves each choice."""
    original = page.request.get("/api/settings").json()
    page.request.put("/api/settings", data={
        "compaction_provider": "ollama",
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
            page.locator('[role="option"][data-value="on"]').click()
        assert saved.value.ok
        assert page.request.get("/api/settings").json()["compaction_think"] is True

        with page.expect_response(
            lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT",
        ) as turned_off:
            page.get_by_role("combobox", name="Compaction thinking level").click()
            page.locator('[role="option"][data-value="off"]').click()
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
