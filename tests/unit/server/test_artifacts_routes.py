"""The artifacts hub HTTP routes."""

from __future__ import annotations

from pathlib import Path

import pytest

from artifacts import record_artifact
from conversations import ensure_conversation

pytestmark = pytest.mark.unit


def _seed(home: Path, conv: str, name: str) -> Path:
    """Create a file under the container home and index it."""
    path = home / name
    path.write_text("data", encoding="utf-8")
    record_artifact(
        conversation_id=conv, path=str(path), filename=name,
        content_type="text/markdown", agent_name="Claude", sent_at="2026-01-01T00:00:00",
    )
    return path


async def _artifacts(client, **params) -> list[dict]:
    response = await client.get("/api/artifacts", params=params)
    assert response.status == 200
    return (await response.json())["artifacts"]


async def test_list_all(start_server, vc_home: Path) -> None:
    _seed(vc_home, "c1", "a.md")
    _seed(vc_home, "c2", "b.md")
    client = await start_server()
    artifacts = await _artifacts(client)
    assert len(artifacts) == 2
    assert {a["status"] for a in artifacts} == {"present"}


async def test_list_scoped_by_conversation(start_server, vc_home: Path) -> None:
    _seed(vc_home, "c1", "a.md")
    _seed(vc_home, "c2", "b.md")
    client = await start_server()
    assert [a["conversation_id"] for a in await _artifacts(client, conversation_id="c1")] == ["c1"]


async def test_list_joins_conversation_titles(start_server, vc_home: Path) -> None:
    """Each artifact carries its conversation's title, 'Untitled' if untitled, None if gone."""
    _seed(vc_home, "c1", "a.md")
    _seed(vc_home, "c2", "b.md")
    _seed(vc_home, "gone", "c.md")
    ensure_conversation("c1", title="My Chat", profile_id="omnideck")
    ensure_conversation("c2", title="", profile_id="omnideck")
    client = await start_server()
    titles = {a["filename"]: a["conversation_title"] for a in await _artifacts(client)}
    assert titles == {"a.md": "My Chat", "b.md": "Untitled", "c.md": None}


async def test_list_marks_missing_files(start_server, vc_home: Path) -> None:
    _seed(vc_home, "c1", "here.md")
    _seed(vc_home, "c1", "gone.md").unlink()
    client = await start_server()
    statuses = {a["filename"]: a["status"] for a in await _artifacts(client)}
    assert statuses == {"here.md": "present", "gone.md": "missing"}


async def test_get_one(start_server, vc_home: Path) -> None:
    _seed(vc_home, "c1", "one.md")
    client = await start_server()
    artifact_id = (await _artifacts(client))[0]["id"]
    body = await (await client.get(f"/api/artifacts/{artifact_id}")).json()
    assert body["filename"] == "one.md"
    assert body["status"] == "present"


async def test_get_unknown_id_returns_404(start_server, vc_home: Path) -> None:
    client = await start_server()
    assert (await client.get("/api/artifacts/nope")).status == 404


async def test_delete_entry_only_keeps_file(start_server, vc_home: Path) -> None:
    path = _seed(vc_home, "c1", "keep.md")
    client = await start_server()
    artifact_id = (await _artifacts(client))[0]["id"]
    assert (await client.delete(f"/api/artifacts/{artifact_id}")).status == 204
    assert await _artifacts(client) == []
    assert path.is_file()


async def test_delete_with_file_unlinks(start_server, vc_home: Path) -> None:
    path = _seed(vc_home, "c1", "remove.md")
    client = await start_server()
    artifact_id = (await _artifacts(client))[0]["id"]
    assert (await client.delete(f"/api/artifacts/{artifact_id}?delete_file=true")).status == 204
    assert not path.exists()


async def test_delete_unknown_id_returns_404(start_server, vc_home: Path) -> None:
    client = await start_server()
    assert (await client.delete("/api/artifacts/nope")).status == 404


async def test_prune_removes_only_missing(start_server, vc_home: Path) -> None:
    _seed(vc_home, "c1", "here.md")
    _seed(vc_home, "c1", "gone.md").unlink()
    client = await start_server()
    response = await client.post("/api/artifacts/prune-missing")
    assert await response.json() == {"removed": 1}
    assert [a["filename"] for a in await _artifacts(client)] == ["here.md"]


async def test_prune_scoped_by_conversation(start_server, vc_home: Path) -> None:
    _seed(vc_home, "c1", "g1.md").unlink()
    _seed(vc_home, "c2", "g2.md").unlink()
    client = await start_server()
    response = await client.post("/api/artifacts/prune-missing?conversation_id=c1")
    assert await response.json() == {"removed": 1}
    assert {a["conversation_id"] for a in await _artifacts(client)} == {"c2"}
