"""Tests for the export/import pack logic.

Covers building profile and skill packs (with the include-skills and
include-model options) and importing them back — fresh id assignment, skill-name
de-duplication, and attaching an imported profile to its freshly created skills.
"""

import pytest

from agents import AgentProfile, AgentProfileStore
from packs import (
    Pack,
    PackedProfile,
    PackedSkill,
    build_profile_pack,
    build_skill_pack,
    import_pack,
)
from skills import SkillRecord, SkillStore


@pytest.fixture
def profiles(tmp_path) -> AgentProfileStore:
    return AgentProfileStore(tmp_path / "agent_profiles")


@pytest.fixture
def skills(tmp_path) -> SkillStore:
    return SkillStore(tmp_path / "skills")


def _profile(**overrides) -> AgentProfile:
    defaults = {
        "id": "researcher",
        "name": "Researcher",
        "system_prompt": "You research.",
        "provider": "anthropic",
        "model": "claude-x",
    }
    defaults.update(overrides)
    return AgentProfile(**defaults)


def _skill(**overrides) -> SkillRecord:
    defaults = {"id": "coder", "name": "Coder", "prompt": "Write code.", "tool_categories": ["coding"]}
    defaults.update(overrides)
    return SkillRecord(**defaults)


def _packed_profile(**overrides) -> PackedProfile:
    defaults = {"name": "Researcher", "system_prompt": "You research."}
    defaults.update(overrides)
    return PackedProfile(**defaults)


def _packed_skill(**overrides) -> PackedSkill:
    defaults = {"name": "Coder", "prompt": "Write code.", "tool_categories": ["coding"]}
    defaults.update(overrides)
    return PackedSkill(**defaults)


# ── Build ─────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_build_profile_pack_missing_profile_raises(profiles, skills):
    with pytest.raises(KeyError):
        build_profile_pack("nope", profiles=profiles, skills=skills, include_skills=False, include_model=True)


@pytest.mark.unit
def test_build_profile_pack_carries_all_settings(profiles, skills):
    profiles.save(_profile(system_prompt="secret prompt", temperature=0.4))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=True)
    assert pack.kind == "omnideck.pack"
    assert len(pack.profiles) == 1
    assert pack.skills == []
    p = pack.profiles[0]
    assert p.system_prompt == "secret prompt"
    assert p.temperature == 0.4
    assert p.provider == "anthropic"
    assert p.model == "claude-x"


@pytest.mark.unit
def test_build_profile_pack_carries_no_on_disk_id(profiles, skills):
    # The pack is a shim over the stored record: the on-disk id never travels.
    profiles.save(_profile())
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=True)
    assert not hasattr(pack.profiles[0], "id")


@pytest.mark.unit
def test_build_profile_pack_exclude_model_clears_provider_and_model_but_keeps_prompt(profiles, skills):
    profiles.save(_profile(system_prompt="always here"))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=False)
    p = pack.profiles[0]
    assert p.provider == ""
    assert p.model == ""
    assert p.system_prompt == "always here"


@pytest.mark.unit
def test_build_profile_pack_exclude_model_clears_model_bound_inference_settings(profiles, skills):
    profiles.save(
        _profile(
            temperature=0.4,
            reasoning_effort="high",
            context_window=8000,
            # App-orchestration setting, not tied to a specific model, so it stays.
            max_iterations=12,
        )
    )
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=False)
    p = pack.profiles[0]
    assert p.temperature is None
    assert p.reasoning_effort is None
    assert p.context_window is None
    assert p.max_iterations == 12


@pytest.mark.unit
def test_build_profile_pack_include_model_keeps_inference_settings(profiles, skills):
    profiles.save(_profile(temperature=0.4, context_window=8000))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=True)
    p = pack.profiles[0]
    assert p.temperature == 0.4
    assert p.context_window == 8000


@pytest.mark.unit
def test_build_profile_pack_include_skills_embeds_attached_records_inline(profiles, skills):
    skills.save(_skill(id="coder", name="Coder"))
    skills.save(_skill(id="searcher", name="Searcher", tool_categories=["webfetch"]))
    profiles.save(_profile(skills=["coder", "searcher"]))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=True, include_model=True)
    # Skills ride inside the profile, by content — not in the top-level list.
    assert pack.skills == []
    assert {s.name for s in pack.profiles[0].skills} == {"Coder", "Searcher"}


@pytest.mark.unit
def test_build_profile_pack_include_skills_skips_dangling_reference(profiles, skills):
    skills.save(_skill(id="coder", name="Coder"))
    profiles.save(_profile(skills=["coder", "ghost"]))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=True, include_model=True)
    assert {s.name for s in pack.profiles[0].skills} == {"Coder"}


@pytest.mark.unit
def test_build_profile_pack_omits_browser_capability_and_assignment(profiles, skills):
    skills.save(_skill(id="browser", name="Browser", tool_categories=["browser"]))
    profiles.save(
        _profile(
            skills=["browser"],
            browser_profile_id="work",
        )
    )

    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=True, include_model=True)

    assert pack.profiles[0].skills == []
    assert "browser_profile_id" not in pack.profiles[0].model_dump()


@pytest.mark.unit
def test_build_profile_pack_without_include_skills_leaves_profile_skill_free(profiles, skills):
    skills.save(_skill())
    profiles.save(_profile(skills=["coder"]))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=True)
    # No embedded records and no lingering references: the agent packs skill-free.
    assert pack.skills == []
    assert pack.profiles[0].skills == []


@pytest.mark.unit
def test_build_skill_pack_missing_skill_raises(skills):
    with pytest.raises(KeyError):
        build_skill_pack("nope", skills=skills)


@pytest.mark.unit
def test_skill_pack_leaves_out_legacy_and_connection_categories(skills):
    skills.save(_skill(tool_categories=["coding", "email", "mcp", "integration:abc"]))
    pack = build_skill_pack("coder", skills=skills)
    assert pack.skills[0].tool_categories == ["coding"]


@pytest.mark.unit
def test_build_skill_pack_packs_single_skill(skills):
    skills.save(_skill())
    pack = build_skill_pack("coder", skills=skills)
    assert pack.profiles == []
    assert len(pack.skills) == 1
    assert pack.skills[0].name == "Coder"


@pytest.mark.unit
def test_build_skill_pack_rejects_application_managed_browser_skill(skills):
    skills.save(_skill(id="browser", name="Browser", tool_categories=["browser"]))

    with pytest.raises(KeyError):
        build_skill_pack("browser", skills=skills)


# ── Import ────────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_import_pack_rejects_foreign_kind(profiles, skills):
    with pytest.raises(ValueError, match="omnideck pack"):
        import_pack(Pack(kind="something.else"), profiles=profiles, skills=skills)


@pytest.mark.unit
def test_import_pack_rejects_newer_version(profiles, skills):
    with pytest.raises(ValueError, match="newer version"):
        import_pack(Pack(version=999), profiles=profiles, skills=skills)


@pytest.mark.unit
def test_import_pack_rejects_empty(profiles, skills):
    with pytest.raises(ValueError, match="no agents or skills"):
        import_pack(Pack(), profiles=profiles, skills=skills)


@pytest.mark.unit
def test_import_pack_rejects_browser_capability_before_writing_any_records(profiles, skills):
    pack = Pack(
        skills=[
            _packed_skill(name="Safe"),
            _packed_skill(name="Browser", tool_categories=["browser"]),
        ]
    )

    with pytest.raises(ValueError, match="Browser access"):
        import_pack(pack, profiles=profiles, skills=skills)

    assert skills.list() == []


@pytest.mark.unit
def test_import_pack_skill_creates_fresh_id(profiles, skills):
    summary = import_pack(Pack(skills=[_packed_skill(name="Coder")]), profiles=profiles, skills=skills)
    assert len(summary.skills) == 1
    created = summary.skills[0]
    assert created.name == "Coder"
    assert skills.get(created.id) is not None


@pytest.mark.unit
def test_import_pack_dedupes_colliding_skill_name(profiles, skills):
    skills.save(_skill(id="existing", name="Coder"))
    summary = import_pack(Pack(skills=[_packed_skill(name="Coder")]), profiles=profiles, skills=skills)
    assert summary.skills[0].name == "Coder (imported)"
    # Both records now exist with distinct ids and names.
    names = {r.name for r in skills.list()}
    assert names == {"Coder", "Coder (imported)"}


@pytest.mark.unit
def test_import_pack_dedupes_second_collision(profiles, skills):
    skills.save(_skill(id="a", name="Coder"))
    skills.save(_skill(id="b", name="Coder (imported)"))
    summary = import_pack(Pack(skills=[_packed_skill(name="Coder")]), profiles=profiles, skills=skills)
    assert summary.skills[0].name == "Coder (imported 2)"


@pytest.mark.unit
def test_import_pack_profile_creates_fresh_id(profiles, skills):
    summary = import_pack(Pack(profiles=[_packed_profile(name="Researcher")]), profiles=profiles, skills=skills)
    assert len(summary.profiles) == 1
    created = summary.profiles[0]
    assert profiles.get(created.id) is not None


@pytest.mark.unit
def test_import_pack_dedupes_colliding_profile_name(profiles, skills):
    profiles.save(_profile(id="existing", name="Researcher"))
    summary = import_pack(Pack(profiles=[_packed_profile(name="Researcher")]), profiles=profiles, skills=skills)
    assert summary.profiles[0].name == "Researcher (imported)"


@pytest.mark.unit
def test_import_pack_attaches_profile_to_its_bundled_skills(profiles, skills):
    # A profile carrying its skill inline: the imported profile points at the
    # freshly created skill record.
    pack = Pack(profiles=[_packed_profile(skills=[_packed_skill(name="Coder")])])
    summary = import_pack(pack, profiles=profiles, skills=skills)
    assert len(summary.skills) == 1
    assert summary.profiles[0].skills == [summary.skills[0].id]


@pytest.mark.unit
def test_import_pack_skill_free_profile_imports_with_no_skills(profiles, skills):
    summary = import_pack(Pack(profiles=[_packed_profile(skills=[])]), profiles=profiles, skills=skills)
    assert summary.profiles[0].skills == []
    assert summary.skills == []


@pytest.mark.unit
def test_imported_profile_starts_without_local_browser_profile(profiles, skills):
    packed = Pack.model_validate(
        {
            "profiles": [
                {
                    "name": "Researcher",
                    "browser_profile_id": "work",
                }
            ]
        }
    )

    summary = import_pack(packed, profiles=profiles, skills=skills)

    assert summary.profiles[0].browser_profile_id is None


# ── Round trip ─────────────────────────────────────────────────────────────


@pytest.mark.unit
def test_roundtrip_with_skills_lands_a_complete_copy(profiles, skills):
    skills.save(_skill(id="coder", name="Coder"))
    profiles.save(_profile(id="researcher", skills=["coder"], system_prompt="hello"))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=True, include_model=True)

    summary = import_pack(pack, profiles=profiles, skills=skills)
    assert len(summary.profiles) == 1
    assert len(summary.skills) == 1
    imported = summary.profiles[0]
    assert imported.system_prompt == "hello"
    assert imported.skills == [summary.skills[0].id]
    # Originals still present alongside the imported copies.
    assert len(profiles.list(include_disabled=True)) == 2
    assert len(skills.list()) == 2


@pytest.mark.unit
def test_roundtrip_without_skills_lands_a_skill_free_copy(profiles, skills):
    # The point of the option: export without skills, and the imported agent has
    # none — it does not silently re-attach to the same-id skills on this install.
    skills.save(_skill(id="coder", name="Coder"))
    profiles.save(_profile(id="researcher", skills=["coder"]))
    pack = build_profile_pack("researcher", profiles=profiles, skills=skills, include_skills=False, include_model=True)

    summary = import_pack(pack, profiles=profiles, skills=skills)
    assert summary.profiles[0].skills == []
    assert summary.skills == []
    # No new skill was created; only the original remains.
    assert len(skills.list()) == 1


@pytest.mark.unit
def test_import_pack_gives_a_profile_without_a_threshold_the_default(profiles, skills):
    summary = import_pack(Pack(profiles=[PackedProfile(name="Researcher")]), profiles=profiles, skills=skills)

    assert summary.profiles[0].compaction_threshold == AgentProfile(id="x", name="x").compaction_threshold
