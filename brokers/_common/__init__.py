"""Startup and operation dispatch shared by the brokers.

Process readiness and exit conventions belong to ``broker_runtime``. Reading the
spawn environment and dispatching granted operations happen here.
"""

from ._calendar_recurrence import normalize_recurrence_rule, normalize_time_zone
from ._calendar_refs import CalendarTarget, InvalidCalendarRef, decode_event_ref, decode_series_ref, encode_event_ref, encode_series_ref
from ._dispatch import OperationHandler, dispatch_granted_operation
from ._env import capture_connection_fields, env_required, parse_bool
from ._runtime import run_integration_broker

__all__ = [
    "CalendarTarget",
    "InvalidCalendarRef",
    "OperationHandler",
    "capture_connection_fields",
    "decode_event_ref",
    "decode_series_ref",
    "dispatch_granted_operation",
    "encode_event_ref",
    "encode_series_ref",
    "env_required",
    "normalize_recurrence_rule",
    "normalize_time_zone",
    "parse_bool",
    "run_integration_broker",
]
