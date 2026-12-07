"""E2E tests for agent profile management — edit, duplicate, delete."""

from playwright.sync_api import Page, expect

from tests.e2e.pages import AgentsPage


def _create_profile(page: Page, name: str) -> str:
    """Create a profile via API and return its ID."""
    profile_id = f"test_{name.lower().replace(' ', '_')}"
    page.request.post("/api/profiles", data={
        "id": profile_id,
        "name": name,
        "description": "test profile",
        "model": "",
        "skills": [],
    })
    return profile_id


def _delete_profile(page: Page, profile_id: str):
    """Delete a profile via API."""
    page.request.delete(f"/api/profiles/{profile_id}")


def test_edit_profile_persists(page: Page):
    """Edit an existing profile's name and description, verify changes saved."""
    profile_id = _create_profile(page, "Edit Target")
    try:
        agents = AgentsPage(page).goto()
        agents.profiles.select(profile_id)

        agents.builder.name_input.fill("Edited Agent")
        agents.builder.description_input.fill("Updated description")
        agents.builder.save()
        expect(page.get_by_text("Changes saved", exact=True)).to_be_visible()

        profile = page.request.get(f"/api/profiles/{profile_id}").json()
        assert profile["name"] == "Edited Agent"
        assert profile["description"] == "Updated description"
    finally:
        _delete_profile(page, profile_id)


def test_duplicate_profile(page: Page):
    """Duplicate a profile and verify the copy exists with correct values."""
    profile_id = _create_profile(page, "Dup Source")
    try:
        agents = AgentsPage(page).goto()
        agents.profiles.select(profile_id)
        agents.builder.duplicate()
        expect(agents.builder.name_input).to_have_value("Dup Source (copy)")

        profiles = page.request.get("/api/profiles").json()
        copies = [p for p in profiles if "Dup Source" in p["name"] and p["id"] != profile_id]
        assert len(copies) == 1, f"Expected 1 copy, got {len(copies)}"

        _delete_profile(page, copies[0]["id"])
    finally:
        _delete_profile(page, profile_id)


def test_delete_profile(page: Page):
    """Delete a profile via the UI and verify it's gone."""
    profile_id = _create_profile(page, "Delete Me")
    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.delete()
    expect(page.get_by_test_id("agents-list")).to_be_visible()
    expect(agents.profiles.item(profile_id)).to_have_count(0)

    profiles = page.request.get("/api/profiles").json()
    assert not any(p["id"] == profile_id for p in profiles)
