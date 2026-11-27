"""Call connection-bound integration tools through the ``tools`` front door."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from integrations import IntegrationConnection
from tools import connection_tools

BROKER: dict[str, Callable[..., Any]] = {}


async def _invoke(*args: Any, **kwargs: Any) -> Any:
    return await BROKER["call"](*args, **kwargs)


def tool_for(operation_id: str) -> Callable[..., Any]:
    """Return an async caller that binds ``operation_id`` to the given integration id."""

    async def run(integration_id: str, *args: Any, **kwargs: Any) -> Any:
        connection = IntegrationConnection(
            id=integration_id, slug=integration_id, operation_grants=frozenset({operation_id}),
        )
        [tool] = connection_tools(connection, invoke=_invoke)
        names = list(tool.definition()["function"]["parameters"]["properties"])
        kwargs.update(zip(names, args))
        return await tool(**kwargs)

    return run
