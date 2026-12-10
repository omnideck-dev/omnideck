"""E2E tests for the agent-profile disable feature.

Covers:
  1. A non-default profile can be disabled; it disappears from the chat
     dropdown and /api/profiles (but stays in /api/profiles?include_disabled=true).
  2. Trying to disable the currently-set default_agent shows an inline
     error and leaves the server-side state unchanged.
  3. Disabled profiles render a DISABLED status badge in the agent list.
  4. Re-enabling a disabled profile restores it everywhere.
"""

from playwright.sync_api import Page, expect

from tests.e2e.pages import AgentsPage


def _create_profile_via_api(page: Page, profile_id: str, name: str) -> None:
    """Create a profile via API and confirm 201."""
    resp = page.request.post("/api/profiles", data={
        "id": profile_id,
        "name": name,
        "description": "e2e disable test",
        "model": "",
        "enabled": True,
    })
    assert resp.status == 201, f"Failed to create profile: {resp.status}"


def _delete_profile_via_api(page: Page, profile_id: str) -> None:
    page.request.delete(f"/api/profiles/{profile_id}")


def test_disable_profile_hides_from_chat_dropdown(page: Page):
    """Disabling a non-default profile removes it from the chat selector."""
    profile_id = "e2e_disable_target"
    _create_profile_via_api(page, profile_id, "Disable Me")

    try:
        agents = AgentsPage(page).goto()
        agents.profiles.select(profile_id)

        # Flip the enabled toggle off
        toggle = agents.builder.enabled_toggle
        expect(toggle).to_be_checked()
        agents.builder.set_enabled(False)

        agents.builder.save()
        expect(page.get_by_text("Changes saved", exact=True)).to_be_visible()

        # API: enabled-only list should NOT include it
        enabled_only = page.request.get("/api/profiles").json()
        assert not any(p["id"] == profile_id for p in enabled_only), (
            f"Profile '{profile_id}' still appears in /api/profiles after being disabled"
        )

        # API: include_disabled=true SHOULD include it
        all_profiles = page.request.get("/api/profiles?include_disabled=true").json()
        match = next((p for p in all_profiles if p["id"] == profile_id), None)
        assert match is not None, "Disabled profile missing from include_disabled list"
        assert match["enabled"] is False

        # Chat panel dropdown: the option should not be present
        agents.close()
        chat_selector = page.get_by_label("Agent profile")
        expect(chat_selector).to_be_visible()
        chat_selector.click()
        option = page.get_by_role("option", name="Disable Me", exact=True)
        expect(option).to_have_count(0)
    finally:
        _delete_profile_via_api(page, profile_id)


def test_disable_default_profile_shows_inline_error(page: Page):
    """Attempting to disable the currently-set default_agent is blocked."""
    # Read current default so we can target it precisely
    settings_data = page.request.get("/api/settings").json()
    default_id = settings_data.get("default_agent", "omnideck")

    agents = AgentsPage(page).goto()
    agents.profiles.select(default_id)

    toggle = agents.builder.enabled_toggle
    expect(toggle).to_be_checked()
    agents.builder.set_enabled(False)
    agents.builder.save()

    # Inline error appears
    expect(agents.builder.save_error).to_be_visible()
    expect(agents.builder.save_error).to_contain_text("default")

    # A rejected save preserves the draft; Discard explicitly restores it.
    expect(toggle).not_to_be_checked()
    page.get_by_role("button", name="Discard", exact=True).click()
    expect(toggle).to_be_checked()

    # API confirms no change
    profile = page.request.get(f"/api/profiles/{default_id}").json()
    assert profile["enabled"] is True


def test_disabled_badge_visible_in_profile_list(page: Page):
    """Profiles with enabled=false render a 'disabled' badge."""
    profile_id = "e2e_badge_target"
    _create_profile_via_api(page, profile_id, "Badge Target")
    # Flip it disabled directly via API
    page.request.put(f"/api/profiles/{profile_id}", data={
        "id": profile_id,
        "name": "Badge Target",
        "description": "e2e disable test",
        "model": "",
        "enabled": False,
    })

    try:
        agents = AgentsPage(page).goto()
        item = agents.profiles.item(profile_id)
        expect(item).to_be_visible()
        # A disabled agent is marked with a DISABLED status badge in its row.
        row = item.locator("xpath=ancestor::tr")
        expect(row).to_contain_text("DISABLED")
    finally:
        _delete_profile_via_api(page, profile_id)


def test_reenable_profile_restores_it(page: Page):
    """Re-enabling a disabled profile brings it back in the enabled-only list."""
    profile_id = "e2e_reenable_target"
    _create_profile_via_api(page, profile_id, "Reenable Me")
    page.request.put(f"/api/profiles/{profile_id}", data={
        "id": profile_id,
        "name": "Reenable Me",
        "description": "",
        "model": "",
        "enabled": False,
    })

    try:
        agents = AgentsPage(page).goto()
        agents.profiles.select(profile_id)

        toggle = agents.builder.enabled_toggle
        expect(toggle).not_to_be_checked()
        agents.builder.set_enabled(True)
        agents.builder.save()
        expect(page.get_by_text("Changes saved", exact=True)).to_be_visible()

        # Enabled-only list now includes it
        enabled = page.request.get("/api/profiles").json()
        assert any(p["id"] == profile_id for p in enabled)
    finally:
        _delete_profile_via_api(page, profile_id)
