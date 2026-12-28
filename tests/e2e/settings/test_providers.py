"""E2E tests for the Providers settings tab.

These tests don't create brokered providers (anthropic/openai/openrouter)
because those need real API keys. They do exercise the verification flows
— catalog filtering, modal open/close, Test connection, and a remove +
re-add round-trip on the OpenAI-compatible provider so the rest of the
suite still has the fake model server configured when these finish.
"""

from playwright.sync_api import Page, expect

from tests.e2e.pages import SettingsPage


def test_providers_tab_shows_the_wizard_provider(page: Page):
    """The wizard configured the OpenAI-compatible provider; the tab should list it."""
    SettingsPage(page).goto_providers()

    row = page.get_by_test_id("provider-row-openai_compat")
    expect(row).to_be_visible()
    expect(row).not_to_contain_text("Configured")
    expect(row).not_to_contain_text("Connected")
    expect(page.get_by_test_id("provider-status")).to_have_text("Configured")

    original_viewport = page.viewport_size
    assert original_viewport is not None
    try:
        for width in (1440, 1024):
            page.set_viewport_size({"width": width, "height": 900})
            assert row.evaluate("""element => {
                const host = element.closest('[data-testid="providers-tab"]');
                const gutter = parseFloat(getComputedStyle(element).getPropertyValue('--sp-5'));
                return Math.abs(element.getBoundingClientRect().left
                    - host.getBoundingClientRect().left - gutter) < 1
                    && host.scrollWidth <= host.clientWidth + 1;
            }""")
            page.get_by_test_id("provider-test-btn").scroll_into_view_if_needed()
            expect(page.get_by_test_id("provider-test-btn")).to_be_in_viewport()
    finally:
        page.set_viewport_size(original_viewport)


def test_add_modal_opens_from_add_button(page: Page):
    """Clicking 'Add' opens the catalog modal."""
    SettingsPage(page).goto_providers()

    page.get_by_test_id("providers-add-btn").click()
    expect(page.get_by_test_id("add-provider-modal")).to_be_visible()


def test_catalog_excludes_already_configured_provider(page: Page):
    """OpenAI-compatible is already configured, so its catalog card shouldn't appear."""
    SettingsPage(page).goto_providers()
    page.get_by_test_id("providers-add-btn").click()

    expect(page.get_by_test_id("provider-catalog-card-openai_compat")).to_have_count(0)
    # The four others should all still be available.
    for name in ("ollama", "anthropic", "openai", "openrouter"):
        expect(page.get_by_test_id(f"provider-catalog-card-{name}")).to_be_visible()


def test_aperture_is_offered_only_after_the_experiment_is_turned_on(page: Page):
    """Aperture stays out of the Add list until its experimental switch is on."""
    settings = SettingsPage(page)
    try:
        settings.goto_providers()
        page.get_by_test_id("providers-add-btn").click()
        expect(page.get_by_test_id("provider-catalog-card-anthropic")).to_be_visible()
        expect(page.get_by_test_id("provider-catalog-card-aperture")).to_have_count(0)
        page.get_by_role("button", name="Cancel").click()

        settings.goto_system()
        switch = page.get_by_role("switch", name="Tailscale Aperture")
        expect(switch).not_to_be_checked()
        with page.expect_response(
            lambda r: r.url.endswith("/api/settings") and r.request.method == "PUT",
        ) as saved:
            page.get_by_test_id("aperture-toggle").click()
        assert saved.value.ok
        expect(switch).to_be_checked()

        settings.goto_providers()
        page.get_by_test_id("providers-add-btn").click()
        expect(page.get_by_test_id("provider-catalog-card-aperture")).to_be_visible()
        page.get_by_role("button", name="Cancel").click()
    finally:
        page.request.put("/api/settings", data={"aperture_enabled": False})


def test_add_modal_cancel_closes_it(page: Page):
    """Cancel button in the catalog step dismisses the modal."""
    SettingsPage(page).goto_providers()
    page.get_by_test_id("providers-add-btn").click()
    expect(page.get_by_test_id("add-provider-modal")).to_be_visible()

    page.get_by_role("button", name="Cancel").click()
    expect(page.get_by_test_id("add-provider-modal")).to_have_count(0)


def test_continue_disabled_until_card_selected(page: Page):
    """Continue button is disabled in the catalog step until a card is picked."""
    SettingsPage(page).goto_providers()
    page.get_by_test_id("providers-add-btn").click()

    cont = page.get_by_test_id("provider-catalog-continue-btn")
    expect(cont).to_be_disabled()
    page.get_by_test_id("provider-catalog-card-anthropic").click()
    expect(cont).to_be_enabled()

    page.get_by_role("button", name="Cancel").click()


def test_test_connection_succeeds_for_the_wizard_provider(page: Page):
    """Test connection on the wizard's OpenAI-compatible provider returns a model count."""
    SettingsPage(page).goto_providers()
    page.get_by_test_id("provider-row-openai_compat").click()
    page.get_by_test_id("provider-test-btn").click()

    page.get_by_text("Connected · ", exact=False).wait_for(state="visible", timeout=15_000)


def test_remove_and_re_add_the_wizard_provider(page: Page, fake_llm_url):
    """Remove the OpenAI-compatible provider, verify empty state, then add it back.

    This restores the suite's invariant (the fake model server configured) so
    later tests don't break. Keep this test self-contained: never split the
    remove and re-add into separate tests.
    """
    SettingsPage(page).goto_providers()

    # Remove. ConfirmButton: first click arms, second click fires.
    page.get_by_test_id("provider-row-openai_compat").click()
    page.get_by_test_id("provider-remove-btn").click()
    page.get_by_role("button", name="Confirm remove?").click()

    page.get_by_test_id("providers-empty-add-btn").wait_for(state="visible", timeout=10_000)
    listing = page.request.get("/api/providers").json()
    assert listing.get("providers", []) == []

    page.get_by_test_id("providers-empty-add-btn").click()
    page.get_by_test_id("provider-catalog-card-openai_compat").click()
    page.get_by_test_id("provider-catalog-continue-btn").click()
    page.locator("#provider-url").fill(fake_llm_url)
    page.get_by_test_id("provider-configure-submit-btn").click()

    page.get_by_test_id("provider-row-openai_compat").wait_for(state="visible", timeout=15_000)
    listing = page.request.get("/api/providers").json()
    assert [p["name"] for p in listing.get("providers", [])] == ["openai_compat"]
