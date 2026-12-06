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
