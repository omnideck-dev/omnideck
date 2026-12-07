"""Message framing and shared wording for the app, supervisor and broker sockets."""

from ._framing import RpcError, encode_frame, read_frame, write_frame
from ._operation_errors import UNKNOWN_OUTCOME

__all__ = [
    "RpcError",
    "UNKNOWN_OUTCOME",
    "encode_frame",
    "read_frame",
    "write_frame",
]
