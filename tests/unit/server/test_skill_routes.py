"""CRUD over /api/skills keyed by ``id``.

Create generates an id, rename via PUT keeps the id, a name already in use is
rejected, and delete works on any saved record (starters included).
"""

import pytest

from skills import SkillRecord, save_skill_record

pytestmark = pytest.mark.unit


@pytest.fixture
async def client(start_server):
    return await start_server()


async def test_create_generates_id_and_returns_201(client):
    resp = await client.post("/api/skills", json={"name": "Coder", "prompt": "Write code.", "tool_categories": ["coding"]})
    assert resp.status == 201
    body = await resp.json()
    assert body["id"]
    assert body["name"] == "Coder"
    assert body["tool_categories"] == ["coding"]


async def test_create_honors_explicit_id(client):
    resp = await client.post("/api/skills", json={"id": "coder", "name": "Coder"})
    assert resp.status == 201
    assert (await resp.json())["id"] == "coder"


async def test_create_duplicate_name_rejected(client):
    save_skill_record(SkillRecord(id="coder", name="Coder"))
    resp = await client.post("/api/skills", json={"name": "Coder"})
    assert resp.status == 400
    assert "in use" in (await resp.json())["error"].lower()


async def test_create_invalid_json_returns_400(client):
    resp = await client.post("/api/skills", data=b"{not json", headers={"Content-Type": "application/json"})
    assert resp.status == 400


async def test_list_returns_saved_skills(client):
    save_skill_record(SkillRecord(id="a", name="Alpha"))
    save_skill_record(SkillRecord(id="b", name="Beta"))
    body = await (await client.get("/api/skills")).json()
    assert {r["id"] for r in body} == {"a", "b"}


async def test_get_returns_record(client):
    save_skill_record(SkillRecord(id="coder", name="Coder", prompt="Write code."))
    resp = await client.get("/api/skills/coder")
    assert resp.status == 200
    assert (await resp.json())["prompt"] == "Write code."


async def test_get_unknown_returns_404(client):
    assert (await client.get("/api/skills/nope")).status == 404


async def test_update_renames_and_keeps_id(client):
    save_skill_record(SkillRecord(id="coder", name="Coder"))
    resp = await client.put("/api/skills/coder", json={"name": "Renamed"})
    assert resp.status == 200
    body = await resp.json()
    assert body["id"] == "coder"
    assert body["name"] == "Renamed"


async def test_update_unknown_returns_404(client):
    assert (await client.put("/api/skills/ghost", json={"name": "Ghost"})).status == 404


async def test_update_duplicate_name_rejected(client):
    save_skill_record(SkillRecord(id="coder", name="Coder"))
    save_skill_record(SkillRecord(id="analyst", name="Analyst"))
    assert (await client.put("/api/skills/analyst", json={"name": "Coder"})).status == 400


async def test_delete_returns_204(client):
    save_skill_record(SkillRecord(id="coder", name="Coder"))
    assert (await client.delete("/api/skills/coder")).status == 204


async def test_delete_unknown_returns_404(client):
    assert (await client.delete("/api/skills/ghost")).status == 404
