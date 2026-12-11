"""E2E test for creating an agent profile through the settings UI.

Verifies that every field in the profile builder persists correctly.
The API reads profiles from JSON files on disk (no in-memory cache),
so asserting via the API proves disk persistence.
"""

from playwright.sync_api import Page, expect

from tests.e2e.pages import AgentsPage


def test_create_profile_persists_all_settings(page: Page):
    """Create a new profile via the UI, set every field, save, and verify via API."""
    agents = AgentsPage(page).goto()
    agents.profiles.new()
    builder = agents.builder

    # --- Identity ---
    builder.name_input.fill("")
    builder.name_input.fill("Test Agent")
    builder.description_input.fill("A test profile created by e2e")

    # --- Model (first available) ---
    picker = builder.model_picker
    picker.open()
    items = picker.items()
    items.first.wait_for(state="visible", timeout=10_000)
    selected_model = items.first.get_attribute("data-model-name") or ""
    if selected_model:
        items.first.click()

    # --- System prompt ---
    builder.system_prompt.fill("You are a test agent.")

    # --- Skills (actually select one; never silently skip this assertion) ---
    skill = next(s for s in page.request.get("/api/skills").json() if s["id"] == "coder")
    builder.tools.add("Skills", skill["name"])

    # --- Advanced settings (set every inference field) ---
    builder.open_advanced()
    builder.field("temperature").fill("0.8")
    builder.field("top_k").fill("50")
    builder.field("top_p").fill("0.9")
    builder.field("repeat_penalty").fill("1.2")
    builder.field("context_window").fill("16000")
    builder.field("num_predict").fill("4096")
    builder.field("max_iterations").fill("25")
    page.get_by_test_id("compaction-threshold-select").click()
    page.locator('[role="option"][data-value="0.85"]').click()
    page.get_by_test_id("thinking-level-select").click()
    page.locator('[role="option"][data-value="on"]').click()

    # --- Save ---
    builder.save()
    expect(page.get_by_role("button", name="Save", exact=True)).to_be_visible()

    # --- Verify via API (reads from disk, no cache) ---
    profiles = page.request.get("/api/profiles").json()
    created = next((p for p in profiles if p["name"] == "Test Agent"), None)
    assert created is not None, f"Profile 'Test Agent' not found in {[p['name'] for p in profiles]}"

    # Identity
    assert created["name"] == "Test Agent"
    assert created["description"] == "A test profile created by e2e"

    # Model
    if selected_model:
        assert created["model"] == selected_model

    # System prompt
    assert created["system_prompt"] == "You are a test agent."

    # Skills
    assert skill["id"] in created["skills"]

    # Inference params
    assert created["temperature"] == 0.8
    assert created["top_k"] == 50
    assert created["top_p"] == 0.9
    assert created["repeat_penalty"] == 1.2
    assert created["think"] is True
    assert created["reasoning_effort"] is None

    # Resource limits
    assert created["context_window"] == 16000
    assert created["compaction_threshold"] == 0.85
    assert created["num_predict"] == 4096
    assert created["max_iterations"] == 25

    # Clean up — delete the test profile
    resp = page.request.delete(f"/api/profiles/{created['id']}")
    assert resp.status == 204


def test_new_button_does_not_persist_until_save(page: Page):
    """Clicking + New opens the builder without writing anything to disk."""
    before = {p["id"] for p in page.request.get("/api/profiles").json()}

    agents = AgentsPage(page).goto()
    agents.profiles.new()

    # Discard the draft by navigating back to the list without saving.
    agents.back()

    after = {p["id"] for p in page.request.get("/api/profiles").json()}
    assert before == after, "A profile was persisted without clicking Save"


def test_model_settings_stay_after_create(page: Page):
    """Creating an agent keeps its model settings on screen."""
    agents = AgentsPage(page).goto()
    agents.profiles.new()
    builder = agents.builder
    builder.name_input.fill("Create Keeps Settings")

    picker = builder.model_picker
    picker.open()
    picker.items().first.click()
    builder.open_advanced()
    expect(builder.field("num_predict")).to_be_visible()
    expect(page.get_by_test_id("compaction-threshold-select")).to_have_attribute("data-value", "0.75")

    with page.expect_response(lambda response: response.url.endswith("/api/profiles")
                              and response.request.method == "POST") as created:
        builder.save()
    profile_id = created.value.json()["id"]

    expect(page.get_by_role("button", name="Save")).to_be_visible()
    expect(builder.field("num_predict")).to_be_visible()
    expect(page.get_by_test_id("inference-details-pending")).not_to_be_attached()

    assert page.request.delete(f"/api/profiles/{profile_id}").status == 204
