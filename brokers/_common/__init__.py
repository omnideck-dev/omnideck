"""Operation dispatch shared by tool-integration brokers.

Process readiness and exit conventions belong to ``brokering``; dispatch here
is integration-specific because it enforces operation grants.
"""

from ._calendar_recurrence import normalize_recurrence_rule, normalize_time_zone
from ._calendar_refs import CalendarTarget, InvalidCalendarRef, decode_event_ref, decode_series_ref, encode_event_ref, encode_series_ref
from ._dispatch import OperationHandler, dispatch_granted_operation
from ._runtime import run_integration_broker

__all__ = [
    "CalendarTarget",
    "InvalidCalendarRef",
    "OperationHandler",
    "decode_event_ref",
    "decode_series_ref",
    "dispatch_granted_operation",
    "encode_event_ref",
    "encode_series_ref",
    "normalize_recurrence_rule",
    "normalize_time_zone",
    "run_integration_broker",
]
