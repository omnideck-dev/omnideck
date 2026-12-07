import json

import pytest

from agents import AgentProfile
from tests.unit.migrations.support import run_migration

pytestmark = pytest.mark.unit


def test_fills_the_default_threshold_only_where_it_is_missing(tmp_path):
    folder = tmp_path / "agent_profiles"
    folder.mkdir()
    (folder / "empty.json").write_text(json.dumps({"id": "empty", "name": "Empty", "compaction_threshold": None}))
    (folder / "absent.json").write_text(json.dumps({"id": "absent", "name": "Absent"}))
    (folder / "set.json").write_text(json.dumps({"id": "set", "name": "Set", "compaction_threshold": 0.6}))

    run_migration("018_compaction_threshold_setting", tmp_path)

    default = AgentProfile(id="x", name="x").compaction_threshold
    saved = {path.stem: json.loads(path.read_text())["compaction_threshold"] for path in folder.glob("*.json")}
    assert saved == {"empty": default, "absent": default, "set": 0.6}
