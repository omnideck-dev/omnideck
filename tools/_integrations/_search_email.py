"""Agent tool: search one mailbox for messages matching a text query."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Any

from settings import load_config
from brokering import IntegrationAuthFailed, IntegrationError, IntegrationNotConnected
from integrations import integration_service
from tools._integrations._format import format_envelope
from tools._integrations._messages import auth_failed_message

logger = logging.getLogger(__name__)


async def search_email(
    integration_id: str,
    query: str,
    folder: str = "INBOX",
    limit: int = 20,
    *,
    invoke: Callable[..., Any] = integration_service.invoke,
) -> str:
    """Search one mailbox for messages whose headers or body contain ``query``.

    IMAP search is single-folder — to cover more than one folder, call this
    tool once per folder. Default folder is ``"INBOX"``.

    Args:
        integration_id: Identifier of the email integration.
        query: Text to match (headers or body).
        folder: Mailbox to search (default ``"INBOX"``).
        limit: Maximum matches to return (1-200, default 20).

    Returns:
        Plain text — one matched envelope per line, formatted as
        ``"- [uid] (integration) date  sender  —  subject"`` — or a short empty/error notice.
    """
    app_sock = load_config().integrations.app_sock_path
    try:
        result = await invoke(
            integration_id,
            "email.messages.search",
            {"folder": folder, "query": query, "limit": limit},
            app_sock_path=app_sock,
        )
    except IntegrationNotConnected:
        return f"Integration {integration_id!r} is not connected."
    except IntegrationAuthFailed:
        return auth_failed_message(integration_id)
    except IntegrationError as exc:
        logger.warning("search_email(%r, %r, %r) failed: %s", integration_id, folder, query, exc)
        return f"Failed to search {folder!r}: {exc}"

    headers = result.get("headers", [])
    if not headers:
        return f"No matches for {query!r} in {folder!r}."
    lines = [format_envelope(h, integration_id) for h in headers]
    return f"Matches for {query!r} in {folder!r} ({len(lines)}):\n" + "\n".join(lines)


def build_search_email_tool(integration_ids: Iterable[str], invoke: Callable[..., Any] = integration_service.invoke) -> Callable[..., Any]:
    """Turn-scoped wrapper whose docstring advertises the current IDs."""
    ids = sorted(integration_ids)
    ids_line = ", ".join(repr(i) for i in ids) if ids else "(none registered)"

    async def _search_email(
        integration_id: str,
        query: str,
        folder: str = "INBOX",
        limit: int = 20,
    ) -> str:
        return await search_email(integration_id, query, folder, limit, invoke=invoke)

    _search_email.__name__ = search_email.__name__
    _search_email.__doc__ = (
        "Search one mailbox for messages whose headers or body contain "
        "``query``. IMAP search is single-folder — to cover more than one "
        'folder, call this tool once per folder. Default folder is "INBOX". '
        f"Valid integration IDs: {ids_line}.\n\n"
        "Args:\n"
        "    integration_id: Which integration to search.\n"
        "    query: Text to match (headers or body).\n"
        '    folder: Mailbox to search (default "INBOX").\n'
        "    limit: Maximum matches to return (1-200, default 20).\n\n"
        "Returns:\n"
        "    Plain text — one matched envelope per line, formatted as "
        '"- [uid] (integration) date  sender  —  subject" — or a short empty/error notice.\n'
    )
    return _search_email
