"""A supervisor running in the test process with its files under one directory."""

from pathlib import Path

from integration_catalog import CatalogEntry
from supervisor import Supervisor


class LocalSupervisor:
    def __init__(self, root: Path, catalog: dict[str, CatalogEntry]) -> None:
        self.root = root
        self.catalog = catalog
        self.vault_dir = root / "vault"
        self.app_sock_path = root / "app.sock"
        self.sockets_dir = root / "s"
        self._supervisor = Supervisor(
            vault_dir=self.vault_dir, app_sock_path=self.app_sock_path, sockets_dir=self.sockets_dir,
            host_paths={"downloads": root / "attachments"}, catalog=catalog,
        )

    async def start(self) -> None:
        await self._supervisor.start()

    async def stop(self) -> None:
        await self._supervisor.stop()
