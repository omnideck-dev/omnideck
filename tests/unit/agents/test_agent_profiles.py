"""Tests for agent profiles."""

import json

import pytest

from agents import AgentProfile, AgentProfileStore, make_list_profiles_tool


def _make_profile(**overrides):
    defaults = {
        "id": "test",
        "name": "Test",
        "model": "test-model:7b",
        "system_prompt": "You are a test agent.",
    }
    defaults.update(overrides)
    return AgentProfile(**defaults)


@pytest.fixture
def store(tmp_path):
    return AgentProfileStore(tmp_path / "agent_profiles")


@pytest.mark.unit
def test_minimal_profile():
    p = AgentProfile(id="x", name="X", model="m")
    assert p.id == "x"
    assert p.skills == []
    assert p.temperature is None
    assert p.think is None
    assert p.icon == "bi-robot"
    assert p.enabled is True


@pytest.mark.unit
def test_bootstrap_icon_survives_save_reload_and_duplicate(store):
    profile = _make_profile(icon="bi-bookshelf")
    store.save(profile)
    assert store.get(profile.id).icon == "bi-bookshelf"
    assert store.duplicate(profile.id).icon == "bi-bookshelf"


@pytest.mark.unit
def test_autonomy_toggles_default_true():
    p = AgentProfile(id="x", name="X", model="m")
    assert p.allow_spawn is True
    assert p.allow_load_skills is True
    legacy = AgentProfile.model_validate({"id": "old", "name": "Old", "model": "m"})
    assert legacy.allow_spawn is True
    assert legacy.allow_load_skills is True


@pytest.mark.unit
def test_full_profile():
    p = AgentProfile(
        id="full", name="Full", model="m",
        description="desc",
        system_prompt="prompt", skills=["coder", "browser"],
        temperature=0.5, top_k=40, top_p=0.9,
        repeat_penalty=1.1, num_predict=1000,
        think=True, context_window=32000, max_iterations=10,
    )
    assert p.skills == ["coder", "browser"]
    assert p.temperature == 0.5
    assert p.context_window == 32000


@pytest.mark.unit
def test_roundtrip_serialization():
    p = _make_profile(skills=["coder"], temperature=0.3)
    data = json.loads(json.dumps(p.model_dump()))
    p2 = AgentProfile.model_validate(data)
    assert p2.id == p.id
    assert p2.skills == p.skills
    assert p2.temperature == p.temperature


@pytest.mark.unit
def test_save_and_get(store, tmp_path):
    store.save(_make_profile())
    loaded = store.get("test")
    assert loaded is not None
    assert loaded.name == "Test"
    assert loaded.model == "test-model:7b"
    assert (tmp_path / "agent_profiles" / "test.json").is_file()


@pytest.mark.unit
def test_get_nonexistent(store):
    assert store.get("nope") is None


@pytest.mark.unit
def test_list_profiles_empty(store):
    assert store.list() == []


@pytest.mark.unit
def test_list_profiles_sorted_with_omnideck_first(store):
    store.save(_make_profile(id="zebra", name="Zebra"))
    store.save(_make_profile(id="omnideck", name="Omnideck"))
    store.save(_make_profile(id="alpha", name="Alpha"))
    assert [p.name for p in store.list()] == ["Omnideck", "Alpha", "Zebra"]


@pytest.mark.unit
def test_delete_profile(store):
    store.save(_make_profile())
    assert store.delete("test") is True
    assert store.get("test") is None


@pytest.mark.unit
def test_delete_nonexistent(store):
    assert store.delete("nope") is False


@pytest.mark.unit
def test_save_overwrites(store):
    store.save(_make_profile(name="V1"))
    store.save(_make_profile(name="V2"))
    assert store.get("test").name == "V2"


@pytest.mark.unit
def test_list_filters_disabled_by_default(store):
    store.save(_make_profile(id="on", name="On", enabled=True))
    store.save(_make_profile(id="off", name="Off", enabled=False))
    assert {p.id for p in store.list()} == {"on"}


@pytest.mark.unit
def test_list_include_disabled_returns_all(store):
    store.save(_make_profile(id="on", name="On", enabled=True))
    store.save(_make_profile(id="off", name="Off", enabled=False))
    assert {p.id for p in store.list(include_disabled=True)} == {"on", "off"}


@pytest.mark.unit
def test_get_returns_disabled_profile(store):
    store.save(_make_profile(id="off", name="Off", enabled=False))
    assert store.get("off") is not None


@pytest.mark.unit
def test_legacy_json_without_enabled_loads_as_enabled(store, tmp_path):
    (tmp_path / "agent_profiles").mkdir(parents=True)
    (tmp_path / "agent_profiles" / "legacy.json").write_text(json.dumps({
        "id": "legacy", "name": "Legacy", "model": "m",
    }))
    p = store.get("legacy")
    assert p is not None
    assert p.enabled is True


@pytest.mark.unit
def test_legacy_system_field_ignored(store, tmp_path):
    (tmp_path / "agent_profiles").mkdir(parents=True)
    data = {"id": "old", "name": "Old", "model": "m", "system": True}
    (tmp_path / "agent_profiles" / "old.json").write_text(json.dumps(data))
    p = store.get("old")
    assert p is not None
    assert not hasattr(p, "system")


@pytest.mark.unit
def test_unreadable_profile_file_is_skipped(store, tmp_path):
    store.save(_make_profile(id="good", name="Good"))
    (tmp_path / "agent_profiles" / "broken.json").write_text("{not json")
    assert [p.id for p in store.list()] == ["good"]


@pytest.mark.unit
def test_duplicate_creates_new_id(store):
    store.save(_make_profile())
    clone = store.duplicate("test")
    assert clone.id != "test"
    assert clone.name == "Test (copy)"
    assert clone.model == "test-model:7b"
    assert store.get(clone.id) is not None


@pytest.mark.unit
def test_duplicate_custom_name(store):
    store.save(_make_profile())
    assert store.duplicate("test", new_name="My Clone").name == "My Clone"


@pytest.mark.unit
def test_duplicate_nonexistent_raises(store):
    with pytest.raises(ValueError, match="not found"):
        store.duplicate("nope")


@pytest.mark.unit
def test_duplicate_is_independent(store):
    store.save(_make_profile())
    clone = store.duplicate("test")
    store.save(clone.model_copy(update={"name": "Changed"}))
    assert store.get("test").name == "Test"


@pytest.mark.unit
def test_apply_llm_config_sets_model_on_empty_profiles(store):
    store.save(_make_profile(id="a", name="A", model=""))
    store.save(_make_profile(id="b", name="B", model=""))
    store.apply_llm_config("new-model:32b", provider="ollama", context_window=None)
    assert store.get("a").model == "new-model:32b"
    assert store.get("b").model == "new-model:32b"


@pytest.mark.unit
def test_apply_llm_config_skips_profiles_with_model(store):
    store.save(_make_profile(id="a", name="A", model="existing:7b"))
    store.save(_make_profile(id="b", name="B", model=""))
    store.apply_llm_config("new-model:32b", provider="ollama", context_window=None)
    assert store.get("a").model == "existing:7b"
    assert store.get("b").model == "new-model:32b"


@pytest.mark.unit
def test_apply_llm_config_sets_provider_and_context_window(store):
    store.save(_make_profile(id="a", name="A", model=""))
    store.apply_llm_config("claude-x", provider="anthropic", context_window=64000)
    updated = store.get("a")
    assert updated.model == "claude-x"
    assert updated.provider == "anthropic"
    assert updated.context_window == 64000


@pytest.mark.unit
def test_apply_llm_config_new_provider_replaces_an_old_context_size(store):
    store.save(_make_profile(id="a", name="A", model="", context_window=32_000))
    store.apply_llm_config("bedrock/openai.gpt-5.6-sol", provider="aperture", context_window=None)
    assert store.get("a").context_window is None


@pytest.mark.unit
def test_apply_llm_config_keeps_the_ollama_context_size_from_setup(store):
    store.save(_make_profile(id="a", name="A", model="", context_window=32_000))
    store.apply_llm_config("qwen3:8b", provider="ollama", context_window=64_000)
    assert store.get("a").context_window == 64_000


@pytest.mark.unit
def test_default_returns_profile_with_given_id(store):
    store.save(_make_profile(id="omnideck", name="Omnideck"))
    store.save(_make_profile(id="code_expert", name="Code Expert"))
    assert store.default("code_expert").id == "code_expert"


@pytest.mark.unit
def test_default_raises_when_missing(store):
    with pytest.raises(RuntimeError, match="not found"):
        store.default("omnideck")


@pytest.mark.unit
def test_list_profiles_tool_lists_enabled_profiles(store):
    store.save(_make_profile(id="alpha", name="Alpha", description="first", skills=["coder"]))
    store.save(_make_profile(id="off", name="Off", enabled=False))
    output = make_list_profiles_tool(store)()
    assert output.startswith("Available agent profiles:")
    assert "alpha: Alpha — first (model=test-model:7b, skills=['coder'])" in output
    assert "off" not in output


@pytest.mark.unit
def test_list_profiles_tool_reports_none(store):
    assert make_list_profiles_tool(store)() == "No agent profiles available."


@pytest.mark.unit
def test_list_profiles_tool_name_and_docstring(store):
    tool = make_list_profiles_tool(store)
    assert tool.__name__ == "list_agent_profiles"
    assert tool.__doc__
