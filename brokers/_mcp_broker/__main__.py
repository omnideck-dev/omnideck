"""One isolated MCP broker process per configured integration."""

import asyncio
import os
import sys
from pathlib import Path

from broker_runtime import (
    AUTH_FAIL,
    GENERIC_ERROR,
    PROCESS_UMASK,
    CredentialRejected,
    disable_core_dumps,
    operation_grants_from_env,
)
from brokers._common import capture_connection_fields, env_required, run_integration_broker

from ._session import create_session


async def _run() -> None:
    fields = capture_connection_fields(("MCP_ENDPOINT", "MCP_ACCESS_TOKEN"))
    await run_integration_broker(
        Path(env_required("BROKER_SOCKET")), fields,
        operation_grants_from_env(env_required("OPERATION_GRANTS")), create_session,
    )


if __name__ == "__main__":
    os.umask(PROCESS_UMASK)
    disable_core_dumps()
    try:
        asyncio.run(_run())
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except CredentialRejected as exc:
        sys.exit(AUTH_FAIL if exc.code == "AUTH" else GENERIC_ERROR)
    except Exception:  # noqa: BLE001
        sys.exit(1)
