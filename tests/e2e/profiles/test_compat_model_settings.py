"""E2E tests: model settings for the OpenAI-compatible provider the fake model server answers as."""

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


def test_compat_fields_stay_after_save(page, provider_profile, save_profile):
    """Saving keeps every model setting on screen."""
    profile_id = provider_profile("test_prov_compat_save", "openai_compat")

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()
    agents.builder.field("temperature").fill("0.7")
    save_profile(agents, profile_id)

    for name in VISIBLE_FIELDS:
        expect(agents.builder.field(name)).to_be_visible()
    expect(agents.builder.field("temperature")).to_have_value("0.7")


def test_compat_model_switch_resets_settings(page, provider_profile, save_profile):
    """Opening an agent keeps its model settings, and choosing another model resets them to auto."""
    profile_id = provider_profile(
        "test_prov_compat_switch", "openai_compat", model="fake-model",
        temperature=0.5, top_p=0.9, num_predict=60000, compaction_threshold=0.6,
    )

    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    agents.builder.open_advanced()
    expect(agents.builder.field("num_predict")).to_have_value("60000")

    agents.builder.model_picker.select("qwen3.5:cloud")

    expect(agents.builder.field("num_predict")).to_have_value("")
    stored = save_profile(agents, profile_id)
    assert stored["model"] == "qwen3.5:cloud"
    for name in ("temperature", "top_k", "top_p", "num_predict", "think", "reasoning_effort", "context_window"):
        assert stored.get(name) is None
    assert stored["compaction_threshold"] == 0.6


def test_missing_saved_provider_can_be_replaced_in_picker(page, provider_profile):
    """A stale saved provider must not trap the picker on an unavailable tab."""
    profile_id = provider_profile("test_missing_provider", "openrouter", model="old-model")
    providers = page.request.get("/api/providers").json()["providers"]
    assert [provider["name"] for provider in providers] == ["openai_compat"]
    agents = AgentsPage(page).goto()
    agents.profiles.select(profile_id)
    page.get_by_test_id("model-picker-trigger").click()
    expect(page.get_by_role("button", name="Refresh openai_compat models")).to_be_visible()
    row = page.get_by_test_id("model-item").first
    expect(row).to_be_visible()
    model_name = row.get_attribute("data-model-name")
    assert page.request.get(f"/api/profiles/{profile_id}").json()["provider"] == "openrouter"
    row.click()
    assert page.request.get(f"/api/profiles/{profile_id}").json()["provider"] == "openrouter"
    with page.expect_response(lambda response: response.url.endswith(f"/api/profiles/{profile_id}")
                              and response.request.method == "PUT") as saved:
        agents.builder.save()
    assert saved.value.ok
    stored = page.request.get(f"/api/profiles/{profile_id}").json()
    assert (stored["provider"], stored["model"]) == ("openai_compat", model_name)
