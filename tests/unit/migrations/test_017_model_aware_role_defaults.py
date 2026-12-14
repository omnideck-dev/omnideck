import json

import pytest

from tests.unit.migrations.support import run_migration

pytestmark = pytest.mark.unit


def test_clears_only_untouched_legacy_role_options(tmp_path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps({
        "vision_options": {
            "num_ctx": 60000,
            "num_predict": 512,
            "temperature": 0.3,
            "top_k": 20,
        },
        "compaction_options": {"num_predict": 4096},
    }))

    run_migration("017_model_aware_role_defaults", tmp_path)

    saved = json.loads(settings_path.read_text())
    assert saved["vision_options"] == {}
    assert saved["compaction_options"] == {"num_predict": 4096}


def test_clears_untouched_legacy_compaction_options(tmp_path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps({
        "compaction_options": {"num_ctx": 32768, "num_predict": 8192, "temperature": 0.3, "top_k": 20},
    }))

    run_migration("017_model_aware_role_defaults", tmp_path)

    assert json.loads(settings_path.read_text())["compaction_options"] == {}


def test_drops_options_the_screen_no_longer_offers(tmp_path):
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(json.dumps({
        "vision_options": {"temperature": 0.2, "top_p": 0.9, "num_predict": 1024, "reasoning_effort": "high"},
        "compaction_options": {"top_k": 10, "num_ctx": 8192, "repeat_penalty": 1.1, "thinking_budget": "standard"},
    }))

    run_migration("017_model_aware_role_defaults", tmp_path)

    saved = json.loads(settings_path.read_text())
    assert saved["vision_options"] == {"num_predict": 1024, "reasoning_effort": "high"}
    assert saved["compaction_options"] == {"num_ctx": 8192, "thinking_budget": "standard"}
