"""E2E tests: OpenAI-compatible provider field visibility."""

from playwright.sync_api import expect

from tests.e2e.pages import AgentsPage


VISIBLE_FIELDS = ("temperature", "top_p", "num_predict", "max_iterations", "thinking-level")
HIDDEN_FIELDS = ("top_k", "repeat_penalty", "context_window")


def test_compat_field_visibility(page, provider_profile):
    """OpenAI-compat shows basic fields and a thinking level, hides Ollama-only fields."""
    provider_profile("test_prov_compat_vis", "openai_compat")

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_compat_vis")
    agents.builder.open_advanced()

    for name in VISIBLE_FIELDS:
        expect(agents.builder.field(name)).to_be_visible()
    for name in HIDDEN_FIELDS:
        expect(agents.builder.field(name)).not_to_be_attached()


def test_compat_reasoning_fields_with_think(page, provider_profile):
    """OpenAI-compat shows Automatic when thinking is on and the model has no known default."""
    provider_profile("test_prov_compat_reason", "openai_compat", think=True)

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_compat_reason")
    agents.builder.open_advanced()

    expect(page.get_by_test_id("thinking-level-select")).to_have_attribute("data-value", "automatic")
    expect(agents.builder.field("temperature")).to_be_visible()


def test_compat_model_without_a_listed_size_asks_for_one(page, provider_profile, save_profile):
    """A model that reports no context size shows the box empty and saves the size the user types."""
    profile_id = provider_profile("test_prov_compat_unsized", "openai_compat", model="unsized-model")

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()

    context = agents.builder.field("context_window")
    expect(context).to_have_value("")
    expect(context).to_have_attribute("placeholder", "not set")
    expect(page.get_by_text("Context Window", exact=True)).to_be_visible()
    expect(page.get_by_text("This model doesn’t report its context size.", exact=False)).to_be_visible()

    context.fill("32768")
    stored = save_profile(agents, profile_id)
    assert stored["context_window"] == 32768
    expect(agents.builder.field("context_window")).to_have_value("32768")
