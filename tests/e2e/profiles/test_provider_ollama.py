"""E2E tests: Ollama provider field visibility."""

from playwright.sync_api import expect

from tests.e2e.pages import AgentsPage


OLLAMA_FIELDS = (
    "temperature", "top_k", "top_p", "repeat_penalty", "context_window",
    "num_predict", "max_iterations", "thinking-level",
)


def test_ollama_shows_all_fields(page, provider_profile):
    """All inference fields are visible when the provider is Ollama."""
    provider_profile("test_prov_ollama_all", "ollama")

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_ollama_all")
    agents.builder.open_advanced()

    for name in OLLAMA_FIELDS:
        expect(agents.builder.field(name)).to_be_visible()


def test_ollama_hides_reasoning_fields(page, provider_profile):
    """Reasoning effort/summary and thinking budget are not shown for Ollama."""
    provider_profile("test_prov_ollama_reason", "ollama", think=True)

    agents = AgentsPage(page).goto()
    agents.profiles.select("test_prov_ollama_reason")
    agents.builder.open_advanced()

    expect(agents.builder.field("reasoning_effort")).not_to_be_attached()
    expect(agents.builder.field("reasoning_summary")).not_to_be_attached()
    expect(agents.builder.field("thinking_budget")).not_to_be_attached()


def test_ollama_fields_stay_after_save(page, provider_profile, save_profile):
    """Saving keeps every Ollama model setting on screen."""
    profile_id = provider_profile("test_prov_ollama_save", "ollama")

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()
    agents.builder.field("temperature").fill("0.7")
    save_profile(agents, profile_id)

    for name in OLLAMA_FIELDS:
        expect(agents.builder.field(name)).to_be_visible()
    expect(agents.builder.field("temperature")).to_have_value("0.7")


def _thinking_options(page) -> list[str]:
    page.get_by_test_id("thinking-level-select").click()
    options = page.get_by_role("option")
    expect(options.first).to_be_visible()
    return [options.nth(i).get_attribute("data-value") for i in range(options.count())]


def test_ollama_thinking_without_levels_is_off_or_on(page, provider_profile, save_profile):
    """A thinking model with no named levels offers only Off and On and saves no level."""
    profile_id = provider_profile("test_prov_ollama_onoff", "ollama", model="kimi-k2.5:cloud")

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()

    expect(agents.builder.field("thinking-level")).to_contain_text("Thinking")
    expect(agents.builder.field("thinking-level")).not_to_contain_text("Thinking Level")
    assert _thinking_options(page) == ["off", "on"]
    page.locator('[role="option"][data-value="on"]').click()

    stored = save_profile(agents, profile_id)
    assert stored.get("think") is True
    assert stored.get("reasoning_effort") is None
    expect(page.get_by_test_id("thinking-level-select")).to_have_attribute("data-value", "on")


def test_ollama_gpt_oss_keeps_its_thinking_levels(page, provider_profile, save_profile):
    """gpt-oss keeps the low, medium and high levels Ollama accepts for it."""
    profile_id = provider_profile("test_prov_ollama_gptoss", "ollama", model="gpt-oss:20b")

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()

    expect(agents.builder.field("thinking-level")).to_contain_text("Thinking Level")
    assert _thinking_options(page) == ["automatic", "low", "medium", "high"]
    page.locator('[role="option"][data-value="high"]').click()

    stored = save_profile(agents, profile_id)
    assert stored.get("think") is True
    assert stored.get("reasoning_effort") == "high"
