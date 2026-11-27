"""Pack export and import over HTTP.

Export returns a downloadable pack with a Content-Disposition header; import
accepts one back and creates fresh copies. These cover the option query params,
404s for unknown items, the download filename, and rejection of malformed
uploads.
"""

import pytest

from agents import AgentProfile, list_agent_profiles, save_agent_profile
from skills import SkillRecord, list_skill_records, save_skill_record

pytestmark = pytest.mark.unit


@pytest.fixture
async def client(start_server):
    return await start_server()


async def test_export_profile_unknown_returns_404(client):
    assert (await client.get("/api/pack/export/profiles/nope")).status == 404


async def test_export_profile_downloads_pack_with_attachment_header(client):
    save_agent_profile(AgentProfile(id="researcher", name="Researcher", system_prompt="hi"))
    resp = await client.get("/api/pack/export/profiles/researcher")
    assert resp.status == 200
    disposition = resp.headers["Content-Disposition"]
    assert "attachment" in disposition
    assert 'filename="Researcher.agent.omnideck.json"' in disposition
    pack = await resp.json(content_type=None)
    assert pack["profiles"][0]["system_prompt"] == "hi"


async def test_export_profile_include_skills_and_exclude_model(client):
    save_skill_record(SkillRecord(id="coder", name="Coder"))
    save_agent_profile(AgentProfile(id="r", name="R", provider="anthropic", model="claude-x", skills=["coder"]))
    resp = await client.get("/api/pack/export/profiles/r", params={"include_skills": "true", "include_model": "false"})
    pack = await resp.json(content_type=None)
    assert pack["profiles"][0]["provider"] == ""
    assert pack["profiles"][0]["model"] == ""
    assert pack["skills"] == []
    assert {s["name"] for s in pack["profiles"][0]["skills"]} == {"Coder"}


async def test_export_profile_rejects_non_boolean_option(client):
    save_agent_profile(AgentProfile(id="r", name="R"))
    assert (await client.get("/api/pack/export/profiles/r", params={"include_skills": "maybe"})).status == 400


async def test_export_skill_unknown_returns_404(client):
    assert (await client.get("/api/pack/export/skills/nope")).status == 404


async def test_export_skill_downloads_pack(client):
    save_skill_record(SkillRecord(id="coder", name="Coder", prompt="Write code."))
    resp = await client.get("/api/pack/export/skills/coder")
    assert resp.status == 200
    assert 'filename="Coder.skill.omnideck.json"' in resp.headers["Content-Disposition"]
    assert (await resp.json(content_type=None))["skills"][0]["prompt"] == "Write code."


async def test_export_browser_skill_returns_404(client):
    save_skill_record(SkillRecord(id="browser", name="Browser", tool_categories=["browser"]))
    assert (await client.get("/api/pack/export/skills/browser")).status == 404


async def _download_name(client, name: str) -> str:
    save_skill_record(SkillRecord(id="named", name=name))
    disposition = (await client.get("/api/pack/export/skills/named")).headers["Content-Disposition"]
    return disposition.split('filename="', 1)[1].removesuffix('"').removesuffix(".skill.omnideck.json")


@pytest.mark.parametrize("name,stem", [
    ("v1.2 Researcher", "v1-2-Researcher"),
    (".hidden", "hidden"),
    ("!!!", "pack"),
])
async def test_download_name_keeps_only_structural_dots(client, name, stem):
    assert await _download_name(client, name) == stem


async def test_download_name_is_capped_without_a_trailing_separator(client):
    stem = await _download_name(client, "a" * 60 + " " + "b" * 40)
    assert len(stem) <= 64
    assert not stem.endswith("-")


@pytest.mark.parametrize("raw", [b"not json {", b"\xff\xfe\x00\x01", b""])
async def test_import_unreadable_upload_returns_400(client, raw):
    assert (await client.post("/api/pack/import", data=raw)).status == 400


async def test_import_empty_pack_returns_400(client):
    resp = await client.post("/api/pack/import", json={"kind": "omnideck.pack"})
    assert resp.status == 400
    assert "no agents or skills" in (await resp.json())["error"].lower()


async def test_import_foreign_kind_returns_400(client):
    resp = await client.post("/api/pack/import", json={"kind": "evil", "skills": [{"id": "x", "name": "X"}]})
    assert resp.status == 400


async def test_import_creates_profiles_and_skills(client):
    body = {
        "kind": "omnideck.pack",
        "version": 1,
        "profiles": [{"name": "Researcher", "skills": [{"name": "Coder", "prompt": "Write code."}]}],
        "skills": [],
    }
    resp = await client.post("/api/pack/import", json=body)
    assert resp.status == 201
    summary = await resp.json()
    assert len(summary["profiles"]) == 1
    assert len(summary["skills"]) == 1
    assert len(list_agent_profiles(include_disabled=True)) == 1
    assert len(list_skill_records()) == 1
    assert summary["profiles"][0]["skills"] == [summary["skills"][0]["id"]]
