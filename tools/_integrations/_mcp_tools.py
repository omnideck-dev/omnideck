"""Connection-bound LLM adapters for explicitly selected remote operations."""

import hashlib
import json
import re
from collections.abc import Callable
from typing import Any

from tool_schemas import SchemaTool
from integrations import IntegrationConnection
from brokering import DiscoveredOperation
from integrations import integration_service


def build_mcp_tool(
    connection: IntegrationConnection,
    operation: DiscoveredOperation,
    invoke: Callable[..., Any] = integration_service.invoke,
) -> SchemaTool:
    """Preserve upstream inputs without adding routing arguments to their schema."""
    # Tool names have provider-specific length/character limits. A stable digest
    # disambiguates both duplicate remote names and sanitized/truncated names.
    identity = f"{connection.id}\0{operation.id}"
    suffix = hashlib.sha256(identity.encode()).hexdigest()[:16]
    readable = re.sub(r"[^a-zA-Z0-9_-]", "_", operation.id[4:])[:42]
    name = f"mcp_{readable}_{suffix}"

    async def call(arguments: dict[str, Any]) -> Any:
        return await invoke(connection.id, operation.id, arguments)

    return SchemaTool(
        name, f"{operation.title} ({connection.label or connection.slug}).\n{operation.description}",
        json.loads(operation.schema_json), call,
    )
