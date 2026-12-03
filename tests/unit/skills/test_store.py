"""Tests for the skill record store.

A SkillRecord is the persisted form of a skill: prompt text plus the tool category
ids it grants, keyed by a stable id with a unique display name. These cover the
JSON round-trip, CRUD by id, name-uniqueness on save, and tolerating bad files.
"""

import json

import pytest

from skills import SESSION_GOAL_SKILL_ID, SkillRecord, SkillStore, make_list_skills_tool


def _record(**overrides) -> SkillRecord:
    defaults = {"id": "coder", "name": "Coder", "prompt": "Write code.", "tool_categories": ["coding"]}
    defaults.update(overrides)
    return SkillRecord(**defaults)


@pytest.fixture
def store(tmp_path):
    return SkillStore(tmp_path / "skills")


@pytest.mark.unit
def test_minimal_record_defaults():
    r = SkillRecord(id="x", name="X")
    assert r.tool_categories == []
    assert r.description == ""


@pytest.mark.unit
def test_record_roundtrip_serialization():
    r = _record(tool_categories=["coding", "memory"], description="d")
    r2 = SkillRecord.model_validate(json.loads(json.dumps(r.model_dump())))
    assert r2 == r


@pytest.mark.unit
def test_save_and_get(store):
    store.save(_record())
    loaded = store.get("coder")
    assert loaded is not None
    assert loaded.name == "Coder"
    assert loaded.tool_categories == ["coding"]


@pytest.mark.unit
def test_get_nonexistent_returns_none(store):
    assert store.get("nope") is None


@pytest.mark.unit
def test_list_empty(store):
    assert store.list() == []


@pytest.mark.unit
def test_list_sorted_by_name(store):
    store.save(_record(id="z", name="Zebra"))
    store.save(_record(id="a", name="Alpha"))
    assert [r.name for r in store.list()] == ["Alpha", "Zebra"]


@pytest.mark.unit
def test_delete(store):
    store.save(_record())
    assert store.delete("coder") is True
    assert store.get("coder") is None


@pytest.mark.unit
def test_delete_nonexistent_returns_false(store):
    assert store.delete("nope") is False


@pytest.mark.unit
def test_save_overwrites_same_id(store):
    store.save(_record(prompt="v1"))
    store.save(_record(prompt="v2"))
    assert store.get("coder").prompt == "v2"


@pytest.mark.unit
def test_stored_one_file_per_id(store, tmp_path):
    store.save(_record())
    assert (tmp_path / "skills" / "coder.json").is_file()


@pytest.mark.unit
def test_duplicate_name_under_different_id_rejected(store):
    store.save(_record(id="coder", name="Coder"))
    with pytest.raises(ValueError, match="name"):
        store.save(_record(id="other", name="Coder"))


@pytest.mark.unit
def test_rename_same_id_is_allowed(store):
    store.save(_record(id="coder", name="Coder"))
    store.save(_record(id="coder", name="Coder 2"))
    assert store.get("coder").name == "Coder 2"


@pytest.mark.unit
def test_broken_file_is_skipped(store, tmp_path):
    (tmp_path / "skills").mkdir(parents=True)
    (tmp_path / "skills" / "broken.json").write_text("{ not valid json")
    store.save(_record())
    assert {r.id for r in store.list()} == {"coder"}


@pytest.mark.unit
def test_get_by_name(store):
    store.save(_record(id="coder", name="Coder"))
    store.save(_record(id="web", name="Web"))
    assert store.get_by_name("Web").id == "web"
    assert store.get_by_name("Missing") is None


@pytest.mark.unit
def test_list_skills_tool_lists_names_and_descriptions(store):
    store.save(_record(id="coder", name="Coder", description="Writes code"))
    store.save(_record(id="web", name="Web", description="Browses"))
    output = make_list_skills_tool(store)()
    assert output == "Available skills:\n  - Coder: Writes code\n  - Web: Browses"


@pytest.mark.unit
def test_list_skills_tool_hides_reserved_skills(store):
    store.save(_record(id=SESSION_GOAL_SKILL_ID, name="Goal"))
    assert make_list_skills_tool(store)() == "No skills available."


@pytest.mark.unit
def test_list_skills_tool_name(store):
    assert make_list_skills_tool(store).__name__ == "list_available_skills"
