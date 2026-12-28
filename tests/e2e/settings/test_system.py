"""E2E tests for system settings page."""

from playwright.sync_api import Page, expect

from tests.e2e.pages import SettingsPage


def _settings_saved(page: Page):
    return page.expect_response(
        lambda response: response.request.method == "PUT" and response.url.endswith("/api/settings")
    )


def test_change_default_agent(page: Page):
    """Change the default agent and verify it persists."""
    settings = SettingsPage(page).goto_system()

    select = settings.system.default_agent_select
    select.click()
    options = page.get_by_role("option").all()
    assert len(options) >= 2, "Need at least 2 profiles to test switching"

    current = select.get_attribute("data-value")
    new_value = next(o.get_attribute("data-value") for o in options if o.get_attribute("data-value") != current)
    with _settings_saved(page):
        page.locator(f'[role="option"][data-value="{new_value}"]').click()

    server_settings = page.request.get("/api/settings").json()
    assert server_settings["default_agent"] == new_value

    # Restore
    select.click()
    with _settings_saved(page):
        page.locator(f'[role="option"][data-value="{current}"]').click()


def test_change_vision_model(page: Page):
    """Change the vision model and verify it persists."""
    settings = SettingsPage(page).goto_system()

    picker = settings.system.vision_model_picker
    original = picker.selected_value()
    with _settings_saved(page):
        new_model = picker.select_different(original)

    server_settings = page.request.get("/api/settings").json()
    assert server_settings["vision_model"] == new_model

    # Restore
    if original:
        with _settings_saved(page):
            picker.select(original)


def test_change_compaction_model(page: Page):
    """Change the compaction model and verify it persists."""
    settings = SettingsPage(page).goto_system()

    picker = settings.system.compaction_model_picker
    original = picker.selected_value()
    with _settings_saved(page):
        new_model = picker.select_different(original)

    server_settings = page.request.get("/api/settings").json()
    assert server_settings["compaction_model"] == new_model

    # Restore
    if original:
        with _settings_saved(page):
            picker.select(original)


def test_change_title_model(page: Page):
    """Change the title model and verify it persists."""
    settings = SettingsPage(page).goto_system()

    picker = settings.system.title_model_picker
    original = picker.selected_value()
    with _settings_saved(page):
        new_model = picker.select_different(original)

    server_settings = page.request.get("/api/settings").json()
    assert server_settings["title_model"] == new_model

    # Restore
    if original:
        with _settings_saved(page):
            picker.select(original)


def test_title_thinking_and_max_output_persist_and_reset_on_model_switch(page: Page):
    original = page.request.get("/api/settings").json()
    page.request.put("/api/settings", data={"title_model": "kimi-k2.5:cloud", "title_think": False, "title_options": {}})
    try:
        settings = SettingsPage(page).goto_system()
        settings.system.open_title_advanced()

        page.get_by_role("combobox", name="Title thinking level").click()
        page.locator('[role="option"][data-value="high"]').click()
        field = settings.system.title_option("num_predict")
        field.fill("400")
        settings.system.save_model_settings("title")

        saved = page.request.get("/api/settings").json()
        assert saved["title_think"] is True
        assert saved["title_options"] == {"reasoning_effort": "high", "num_predict": 400}

        settings.system.title_model_picker.select_different("kimi-k2.5:cloud")
        page.wait_for_timeout(500)

        switched = page.request.get("/api/settings").json()
        assert switched["title_model"] != "kimi-k2.5:cloud"
        assert switched["title_think"] is False
        assert switched["title_options"] == {}
    finally:
        page.request.put("/api/settings", data={
            "title_model": original["title_model"],
            "title_think": original.get("title_think", False),
            "title_options": original.get("title_options", {}),
        })


def test_model_pickers_stay_inside_grouped_rows_at_zoom(page: Page):
    """Zoom must scroll the settings page instead of compressing model rows."""
    settings = SettingsPage(page).goto_system()
    page.evaluate("document.documentElement.style.zoom = '150%'")

    pairs = (
        (page.get_by_test_id("vision-model-setting"), settings.system.vision_model_picker.trigger),
        (page.get_by_test_id("compaction-model-setting"), settings.system.compaction_model_picker.trigger),
        (page.get_by_test_id("title-model-setting"), settings.system.title_model_picker.trigger),
    )
    for row, trigger in pairs:
        row.scroll_into_view_if_needed()
        row_box = row.bounding_box()
        trigger_box = trigger.bounding_box()
        assert row_box is not None
        assert trigger_box is not None
        assert trigger_box["y"] >= row_box["y"]
        assert trigger_box["y"] + trigger_box["height"] <= row_box["y"] + row_box["height"] + 1


def test_vision_advanced_defaults_load(page: Page):
    settings = SettingsPage(page).goto_system()

    server_settings = page.request.get("/api/settings").json()
    assert "vision_think" in server_settings, "vision_think missing — migration 003 did not run"
    assert "vision_options" in server_settings, "vision_options missing — migration 003 did not run"

    settings.system.open_vision_advanced()

    opts = server_settings["vision_options"]
    for key, expected in opts.items():
        field = settings.system.vision_option(key)
        assert field.input_value() == str(expected), (
            f"Field {key} showed {field.input_value()!r}, expected {expected!r}"
        )


def test_change_vision_advanced_settings(page: Page):
    """The thinking level and max output both persist."""
    original = page.request.get("/api/settings").json()
    page.request.put("/api/settings", data={"vision_model": "kimi-k2.5:cloud"})
    try:
        _change_vision_advanced_settings(page, original)
    finally:
        page.request.put("/api/settings", data={
            "vision_model": original["vision_model"],
            "vision_think": original["vision_think"],
            "vision_options": original["vision_options"],
        })


def _change_vision_advanced_settings(page: Page, original: dict) -> None:
    settings = SettingsPage(page).goto_system()
    original_opts = dict(original["vision_options"])

    new_values = {
        "num_predict": 777 if original_opts.get("num_predict") != 777 else 256,
    }

    settings.system.open_vision_advanced()

    puts = []
    page.on("request", lambda request: puts.append(request) if request.method == "PUT" else None)
    level = page.get_by_role("combobox", name="Vision thinking level")
    level.click()
    page.locator('[role="option"][data-value="high"]').click()
    for key, value in new_values.items():
        field = settings.system.vision_option(key)
        field.clear()
        field.press_sequentially(str(value))
    assert puts == []
    settings.system.save_model_settings("vision")
    assert len(puts) == 1

    saved = page.request.get("/api/settings").json()
    assert saved["vision_think"] is True, "vision_think did not persist"
    assert saved["vision_options"].get("reasoning_effort") == "high"
    for key, expected in new_values.items():
        actual = saved["vision_options"][key]
        assert actual == expected, f"{key} did not persist: got {actual!r}, expected {expected!r}"


def test_unsaved_model_settings_ask_before_leaving(page: Page):
    original = page.request.get("/api/settings").json()
    page.request.put("/api/settings", data={"vision_model": "kimi-k2.5:cloud", "vision_think": False, "vision_options": {}})
    try:
        settings = SettingsPage(page).goto_system()
        settings.system.open_vision_advanced()
        field = settings.system.vision_option("num_predict")
        field.fill("4096")

        page.get_by_test_id("settings-tab-skills").click()
        page.get_by_role("button", name="Keep editing").click()
        expect(field).to_have_value("4096")

        page.get_by_test_id("close-view-tab-destination:settings").click()
        page.get_by_role("button", name="Keep editing").click()
        expect(field).to_have_value("4096")

        page.get_by_test_id("close-view-tab-destination:settings").click()
        page.get_by_role("button", name="Discard changes").click()
        expect(page.get_by_test_id("settings-page")).to_have_count(0)
        assert page.request.get("/api/settings").json()["vision_options"] == {}
    finally:
        page.request.put("/api/settings", data={
            "vision_model": original["vision_model"],
            "vision_think": original["vision_think"],
            "vision_options": original["vision_options"],
        })
