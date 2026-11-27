"""Agent tool: delete an entire recurring calendar series."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

from settings import load_config
from brokering import IntegrationError, IntegrationNotConnected, IntegrationPermissionDenied
from integrations import integration_service

logger = logging.getLogger(__name__)


async def delete_event_series(integration_id: str, series_ref: str, *, invoke: Callable[..., Any] = integration_service.invoke) -> str:
    """Permanently delete every occurrence in a recurring series."""
    app_sock = load_config().integrations.app_sock_path
    try:
        await invoke(
            integration_id,
            "calendar.series.delete",
            {"series_ref": series_ref},
            app_sock_path=app_sock,
        )
    except IntegrationNotConnected:
        return f"Integration {integration_id!r} is not connected."
    except IntegrationPermissionDenied:
        return f"Tool access is disabled for {integration_id!r}."
    except IntegrationError as exc:
        logger.warning("delete_event_series(%r) failed: %s", integration_id, exc)
        return f"Failed to delete event series via {integration_id!r}: {exc}"
    return f"Deleted recurring series [series_ref: {series_ref}]."


def build_delete_event_series_tool(integration_ids: Iterable[str], invoke: Callable[..., Any] = integration_service.invoke) -> Callable[..., Any]:
    """Turn-scoped wrapper whose docstring advertises the current IDs."""
    ids = sorted(integration_ids)
    ids_line = ", ".join(repr(i) for i in ids) if ids else "(none registered)"

    async def _delete_event_series(integration_id: str, series_ref: str) -> str:
        return await delete_event_series(integration_id, series_ref, invoke=invoke)

    _delete_event_series.__name__ = delete_event_series.__name__
    _delete_event_series.__doc__ = (
        "Permanently delete every occurrence in a recurring calendar series. "
        "Use delete_event when only one occurrence should be removed. "
        f"Valid integration IDs: {ids_line}.\n\n"
        "Args:\n"
        "    integration_id: Which integration the series belongs to.\n"
        "    series_ref: Opaque whole-series reference from list_events.\n"
    )
    return _delete_event_series
