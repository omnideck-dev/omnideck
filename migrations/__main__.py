"""Fixed container bootstrap command: migrate, restore owners, then start services."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import pwd

from migrations._bootstrap import bootstrap, restore_owner


def main() -> None:
    from settings import load_config

    logging.basicConfig(level=logging.INFO)
    if os.geteuid() != 0:
        raise PermissionError("Container migration bootstrap must run before privilege drop")
    app = pwd.getpwnam("omnideck")
    broker = pwd.getpwnam("broker")
    config = load_config()
    state = Path(config.settings.home_dir)
    vault = Path(os.environ.get("SUPERVISOR_VAULT_DIR", "/var/lib/omnideck/vault"))
    home = Path(config.virtual_computer.home_dir)
    try:
        bootstrap(
            state, vault, container_home=home,
            app_uid=app.pw_uid, app_gid=app.pw_gid, broker_uid=broker.pw_uid, broker_gid=broker.pw_gid,
        )
    finally:
        # The historical welcome migration also seeds files in the virtual home.
        # Restore only root-created files, preserving shared downloads ownership.
        if home.is_dir():
            restore_owner(home, app.pw_uid, app.pw_gid, root_only=True)


if __name__ == "__main__":
    main()
