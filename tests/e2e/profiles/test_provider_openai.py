"""E2E tests: OpenAI provider field visibility."""

from playwright.sync_api import expect

from tests.e2e.pages import AgentsPage


VISIBLE_FIELDS = ("temperature", "top_p", "num_predict", "max_iterations", "thinking-level")
HIDDEN_FIELDS = ("top_k", "repeat_penalty", "context_window")


def test_openai_field_visibility(page, provider_profile):
    """OpenAI shows universal fields and a thinking level but hides Ollama-only fields."""
    provider_profile("test_prov_openai_vis", "openai")

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_openai_vis")
    agents.builder.open_advanced()

    for name in VISIBLE_FIELDS:
        expect(agents.builder.field(name)).to_be_visible()
    for name in HIDDEN_FIELDS:
        expect(agents.builder.field(name)).not_to_be_attached()


def test_openai_reasoning_fields_with_think(page, provider_profile):
    """With thinking on and no level chosen, Automatic shows and sampling fields hide."""
    provider_profile("test_prov_openai_reason", "openai", think=True)

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_openai_reason")
    agents.builder.open_advanced()

    expect(page.get_by_test_id("thinking-level-select")).to_have_attribute("data-value", "automatic")
    expect(agents.builder.field("temperature")).not_to_be_attached()
    expect(agents.builder.field("top_p")).not_to_be_attached()


def test_openai_reasoning_fields_hidden_without_think(page, provider_profile):
    """Without thinking, the level reads Automatic."""
    provider_profile("test_prov_openai_nothink", "openai", think=False)

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_openai_nothink")
    agents.builder.open_advanced()

    expect(page.get_by_test_id("thinking-level-select")).to_have_attribute("data-value", "automatic")


def test_gpt_56_thinking_level_keeps_automatic_for_the_provider_default(page, provider_profile, save_profile):
    """GPT-5.6's provider picks the effort when none is sent, so Automatic stays and no level is marked default."""
    profile_id = provider_profile("test_prov_openai_gpt56", "openai", model="gpt-5.6")

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()

    select = page.get_by_test_id("thinking-level-select")
    expect(select).to_have_attribute("data-value", "automatic")
    select.click()
    expect(page.get_by_role("option")).to_have_count(7)
    for value in ("automatic", "none", "low", "medium", "high", "xhigh", "max"):
        expect(page.locator(f'[role="option"][data-value="{value}"]')).to_be_visible()
    expect(page.get_by_role("option").filter(has_text="(default)")).to_have_count(0)
    page.locator('[role="option"][data-value="low"]').click()

    stored = save_profile(agents, profile_id)
    assert stored.get("think") is True
    assert stored.get("reasoning_effort") == "low"

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()
    expect(page.get_by_test_id("thinking-level-select")).to_have_attribute("data-value", "low")
