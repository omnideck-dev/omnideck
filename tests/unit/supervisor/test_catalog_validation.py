"""The supervisor refuses to start on a catalog that would break broker spawns or tool discovery."""

from pathlib import Path

import pytest

from brokering import BrokerDriver, CatalogEntry, HostPathBinding, IntegrationCatalogEntry, OperationDisplayGroup, model_provider_catalog
from supervisor import HostPath, Supervisor
from brokering import build_integration_catalog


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


@pytest.mark.parametrize("include_test_integrations", [False, True])
async def test_default_catalog_starts(tmp_path: Path, include_test_integrations: bool) -> None:
    catalog = {
        **build_integration_catalog(include_test_integrations=include_test_integrations),
        **model_provider_catalog(),
    }
    sup = supervisor(tmp_path, catalog, downloads(tmp_path))
    await sup.start()
    await sup.stop()


def downloads_entry() -> IntegrationCatalogEntry:
    return IntegrationCatalogEntry(
        slug="test", title="Test", description="Test", category="Test",
        driver=BrokerDriver(
            id="test", command=("true",),
            host_paths=(HostPathBinding(role="downloads", env_var="DOWNLOADS", mode="write"),),
        ),
    )


async def test_host_path_roles_are_checked_by_name(tmp_path: Path) -> None:
    sup = supervisor(tmp_path, {"test": downloads_entry()}, downloads(tmp_path))
    await sup.start()
    await sup.stop()


async def test_unknown_host_path_role_stops_startup(tmp_path: Path) -> None:
    sup = supervisor(tmp_path, {"test": downloads_entry()}, {})
    with pytest.raises(ValueError, match="host-path role 'downloads'"):
        await sup.start()
    assert not (tmp_path / "vault").exists()


async def test_group_of_undeclared_operations_stops_startup(tmp_path: Path) -> None:
    entry = IntegrationCatalogEntry(
        slug="bad", title="Bad", description="Bad", category="Test",
        driver=BrokerDriver(id="test", command=("true",)),
        operations=frozenset({"http.request"}),
        operation_groups=(
            OperationDisplayGroup(id="bad", title="Bad", operation_ids=frozenset({"email.messages.search"})),
        ),
    )
    sup = supervisor(tmp_path, {"bad": entry}, {})
    with pytest.raises(ValueError, match="groups undeclared operations"):
        await sup.start()
    assert not (tmp_path / "vault").exists()
