"""Runtime for broker processes: the RPC server, private control pipe and process hardening."""

from ._control import CredentialRejected, run_with_control
from ._exit_codes import AUTH_FAIL, GENERIC_ERROR
from ._grants import operation_grants_from_env
from ._perms import ATTACHMENT_FILE_MODE, PROCESS_UMASK, SOCKET_MODE, disable_core_dumps
from ._rpc import serve_rpc
from ._session_slot import BrokerSessionSlot

__all__ = [
    "ATTACHMENT_FILE_MODE",
    "AUTH_FAIL",
    "BrokerSessionSlot",
    "CredentialRejected",
    "GENERIC_ERROR",
    "PROCESS_UMASK",
    "SOCKET_MODE",
    "disable_core_dumps",
    "operation_grants_from_env",
    "run_with_control",
    "serve_rpc",
]
