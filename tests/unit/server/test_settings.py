"""Settings persistence and SettingsUpdate validation."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from settings import SettingsFile, SettingsUpdate

pytestmark = pytest.mark.unit


def test_defaults_when_missing(tmp_path):
    s = SettingsFile(tmp_path).load()
    assert s["setup_complete"] is False
    assert s["default_agent"] == "omnideck"
    assert s["direct_providers"] == {}
    assert s["vision_provider"] == ""
    assert s["vision_model"] == ""
    assert s["vision_options"] == {}
    assert s["compaction_provider"] == ""
    assert s["compaction_model"] == ""
    assert s["compaction_options"] == {}
    assert s["title_provider"] == ""
    assert s["title_model"] == ""
    assert s["custom_apps_enabled"] is False
    assert s["custom_tools_enabled"] is False
    assert s["goals_enabled"] is False
    assert s["aperture_enabled"] is False
    assert s["home_app_slug"] is None


def test_defaults_cannot_be_changed_by_a_caller_editing_a_nested_value(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.load()["direct_providers"]["ollama"] = {"base_url": "http://localhost:11434"}
    assert settings.load()["direct_providers"] == {}
    assert SettingsFile(tmp_path / "other").load()["direct_providers"] == {}


def test_missing_custom_apps_setting_is_disabled(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"setup_complete": True}))
    assert SettingsFile(tmp_path).custom_apps_enabled() is False


def test_missing_custom_tools_setting_is_disabled(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"setup_complete": True}))
    assert SettingsFile(tmp_path).custom_tools_enabled() is False


def test_missing_goals_setting_is_disabled(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"setup_complete": True}))
    assert SettingsFile(tmp_path).goals_enabled() is False


def test_goals_toggle_is_persisted(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save(SettingsUpdate(goals_enabled=True).model_dump(exclude_unset=True))
    assert SettingsFile(tmp_path).goals_enabled() is True


def test_loads_from_disk(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({
        "setup_complete": True,
        "default_agent": "code_expert",
        "vision_model": "gemma3:12b",
        "compaction_model": "kimi-k2.5:cloud",
    }))
    s = SettingsFile(tmp_path).load()
    assert s["setup_complete"] is True
    assert s["default_agent"] == "code_expert"
    assert s["vision_model"] == "gemma3:12b"


def test_save_creates_file(tmp_path):
    settings = SettingsFile(tmp_path)
    assert settings.save({"setup_complete": True})["setup_complete"] is True
    assert (tmp_path / "settings.json").exists()


def test_save_merges_with_existing(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save({"setup_complete": True, "vision_model": "gemma3:12b"})
    result = settings.save({"default_agent": "research_agent"})
    assert result["setup_complete"] is True
    assert result["vision_model"] == "gemma3:12b"
    assert result["default_agent"] == "research_agent"


def test_save_overwrites_existing_key(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save({"vision_model": "old"})
    assert settings.save({"vision_model": "new"})["vision_model"] == "new"


def test_save_writes_valid_json(tmp_path):
    SettingsFile(tmp_path).save({"setup_complete": True, "vision_model": "test-model"})
    content = json.loads((tmp_path / "settings.json").read_text())
    assert content["setup_complete"] is True
    assert content["vision_model"] == "test-model"


def test_known_keys_accepted():
    u = SettingsUpdate(setup_complete=True, default_agent="computron")
    assert u.setup_complete is True
    assert u.default_agent == "computron"


def test_home_app_slug_accepted():
    u = SettingsUpdate(home_app_slug="text-lab")
    assert u.home_app_slug == "text-lab"


def test_custom_apps_toggle_accepted():
    u = SettingsUpdate(custom_apps_enabled=True)
    assert u.custom_apps_enabled is True


def test_custom_tools_toggle_accepted():
    u = SettingsUpdate(custom_tools_enabled=True)
    assert u.custom_tools_enabled is True


def test_aperture_toggle_accepted():
    u = SettingsUpdate(aperture_enabled=True)
    assert u.aperture_enabled is True


def test_home_app_slug_rejects_invalid_value():
    with pytest.raises(ValidationError, match="lowercase app slug"):
        SettingsUpdate(home_app_slug="../../escape")


def test_unknown_key_raises():
    with pytest.raises(ValidationError, match="Extra inputs"):
        SettingsUpdate(unknown_setting="value")


def test_direct_providers_accepted():
    u = SettingsUpdate(direct_providers={"ollama": {"base_url": "http://localhost:11434"}})
    assert u.direct_providers == {"ollama": {"base_url": "http://localhost:11434"}}


def test_llm_provider_field_rejected():
    with pytest.raises(ValidationError, match="Extra inputs"):
        SettingsUpdate(llm_provider="openai")


def test_llm_api_key_rejected():
    with pytest.raises(ValidationError, match="Extra inputs"):
        SettingsUpdate(llm_api_key="sk-test")


def test_direct_provider_rejects_missing_base_url():
    with pytest.raises(ValidationError, match="no base_url"):
        SettingsUpdate(direct_providers={"ollama": {}})


def test_direct_provider_rejects_non_http_scheme():
    with pytest.raises(ValidationError, match="http or https"):
        SettingsUpdate(direct_providers={"x": {"base_url": "file:///etc/passwd"}})


def test_direct_provider_rejects_gopher():
    with pytest.raises(ValidationError, match="http or https"):
        SettingsUpdate(direct_providers={"x": {"base_url": "gopher://evil.example.com"}})


def test_direct_provider_rejects_metadata_ip():
    with pytest.raises(ValidationError, match="blocked"):
        SettingsUpdate(direct_providers={"x": {"base_url": "http://169.254.169.254/latest/meta-data"}})


def test_direct_provider_allows_localhost():
    u = SettingsUpdate(direct_providers={"ollama": {"base_url": "http://localhost:11434"}})
    assert u.direct_providers["ollama"]["base_url"] == "http://localhost:11434"


def test_direct_provider_allows_https():
    u = SettingsUpdate(direct_providers={"openai_compat": {"base_url": "https://vllm.example.com/v1"}})
    assert u.direct_providers["openai_compat"]["base_url"] == "https://vllm.example.com/v1"


def test_null_vision_model_accepted():
    u = SettingsUpdate(vision_model=None)
    assert u.vision_model is None


def test_model_fields_set_tracks_provided_fields():
    u = SettingsUpdate(setup_complete=True)
    assert "setup_complete" in u.model_fields_set
    assert "vision_model" not in u.model_fields_set


def test_exclude_unset_omits_defaults():
    u = SettingsUpdate(vision_model="qwen3.5")
    dumped = u.model_dump(exclude_unset=True)
    assert "vision_model" in dumped
    assert "setup_complete" not in dumped
    assert "direct_providers" not in dumped


def test_goals_enabled_reads_the_settings_file_once_across_many_calls(tmp_path, monkeypatch):
    settings = SettingsFile(tmp_path)
    settings.save({"goals_enabled": True})
    reads = []
    original = Path.read_text

    def counted(path, *args, **kwargs):
        if path == tmp_path / "settings.json":
            reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counted)
    for _ in range(50):
        assert settings.goals_enabled() is True
    assert len(reads) <= 1


def test_goals_enabled_sees_a_change_after_a_settings_save(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save({"goals_enabled": True})
    assert settings.goals_enabled() is True
    settings.save({"goals_enabled": False})
    assert settings.goals_enabled() is False


def test_settings_file_changed_on_disk_is_read_again(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save({"goals_enabled": True})
    assert settings.goals_enabled() is True
    (tmp_path / "settings.json").write_text(json.dumps({"goals_enabled": False, "setup_complete": True}))
    assert settings.goals_enabled() is False


def test_cached_settings_cannot_be_changed_by_a_caller(tmp_path):
    settings = SettingsFile(tmp_path)
    settings.save({"direct_providers": {}})
    settings.load()["direct_providers"]["openai"] = {"model": "changed"}
    assert settings.load()["direct_providers"] == {}
