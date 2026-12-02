"""The supervisor refuses to start on a catalog that would break broker spawns or tool discovery."""

from pathlib import Path

import pytest

from integration_catalog import CatalogEntry, model_provider_catalog
from supervisor import HostPath, Supervisor
from tests.catalog_entries import EVERY_INTEGRATION

GMAIL = {"gmail": EVERY_INTEGRATION["gmail"]}


def downloads(tmp_path: Path) -> dict[str, HostPath]:
    return {
        "downloads": HostPath(
            path=tmp_path / "attachments", description="test downloads dir",
            owner="test", group="test", mode=0o3770,
        ),
    }


def supervisor(tmp_path: Path, catalog: dict[str, CatalogEntry], host_paths: dict[str, HostPath]) -> Supervisor:
    return Supervisor(
        vault_dir=tmp_path / "vault", app_sock_path=tmp_path / "app.sock",
        sockets_dir=tmp_path / "s", host_paths=host_paths, catalog=catalog,
    )


async def test_full_catalog_starts(tmp_path: Path) -> None:
    catalog = {**EVERY_INTEGRATION, **model_provider_catalog()}
    sup = supervisor(tmp_path, catalog, downloads(tmp_path))
    await sup.start()
    await sup.stop()


async def test_host_path_roles_are_checked_by_name(tmp_path: Path) -> None:
    sup = supervisor(tmp_path, GMAIL, downloads(tmp_path))
    await sup.start()
    await sup.stop()


async def test_unknown_host_path_role_stops_startup(tmp_path: Path) -> None:
    sup = supervisor(tmp_path, GMAIL, {})
    with pytest.raises(ValueError, match="host-path role 'downloads'"):
        await sup.start()
    assert not (tmp_path / "vault").exists()
