"""Project explicitly granted integration operations into agent tools."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any
import hashlib

from tool_schemas import SchemaTool, callable_to_json_schema

from integrations import IntegrationConnection, integration_service
from tools._integrations._mcp_tools import build_mcp_tool
from tools._integrations._contacts import build_list_contacts_tool
from tools._integrations._contacts import build_search_contacts_tool
from tools._integrations._create_event import build_create_event_tool
from tools._integrations._delete_event import build_delete_event_tool
from tools._integrations._delete_event_series import build_delete_event_series_tool
from tools._integrations._download_email_attachment import build_download_email_attachment_tool
from tools._integrations._drive import build_create_drive_folder_tool
from tools._integrations._drive import build_export_drive_file_tool
from tools._integrations._drive import build_get_drive_file_metadata_tool
from tools._integrations._drive import build_list_drive_files_tool
from tools._integrations._drive import build_search_drive_files_tool
from tools._integrations._drive import build_share_drive_file_tool
from tools._integrations._drive import build_trash_drive_file_tool
from tools._integrations._drive import build_update_drive_file_tool
from tools._integrations._drive import build_upload_drive_file_tool
from tools._integrations._http import build_call_api_tool
from tools._integrations._list_calendars import build_list_calendars_tool
from tools._integrations._list_email_folders import build_list_email_folders_tool
from tools._integrations._list_email_messages import build_list_email_messages_tool
from tools._integrations._list_events import build_list_events_tool
from tools._integrations._move_email import build_move_email_tool
from tools._integrations._read_email_message import build_read_email_message_tool
from tools._integrations._search_email import build_search_email_tool
from tools._integrations._search_events import build_search_events_tool
from tools._integrations._send_email import build_send_email_tool
from tools._integrations._update_event import build_update_event_tool
from tools._integrations._update_event_series import build_update_event_series_tool

ToolBuilder = Callable[[Iterable[str], Callable[..., Any]], Callable[..., Any]]

_BUILDERS: dict[str, ToolBuilder] = {
    "email.mailboxes.list": build_list_email_folders_tool,
    "email.messages.list": build_list_email_messages_tool,
    "email.messages.get": build_read_email_message_tool,
    "email.messages.search": build_search_email_tool,
    "email.attachments.download": build_download_email_attachment_tool,
    "email.messages.move": build_move_email_tool,
    "email.messages.send": build_send_email_tool,
    "calendar.calendars.list": build_list_calendars_tool,
    "calendar.events.list": build_list_events_tool,
    "calendar.events.search": build_search_events_tool,
    "calendar.events.create": build_create_event_tool,
    "calendar.events.update": build_update_event_tool,
    "calendar.events.delete": build_delete_event_tool,
    "calendar.series.update": build_update_event_series_tool,
    "calendar.series.delete": build_delete_event_series_tool,
    "drive.files.list": build_list_drive_files_tool,
    "drive.files.search": build_search_drive_files_tool,
    "drive.files.get_metadata": build_get_drive_file_metadata_tool,
    "drive.files.export": build_export_drive_file_tool,
    "drive.files.upload": build_upload_drive_file_tool,
    "drive.folders.create": build_create_drive_folder_tool,
    "drive.files.update": build_update_drive_file_tool,
    "drive.files.trash": build_trash_drive_file_tool,
    "drive.files.share": build_share_drive_file_tool,
    "contacts.people.list": build_list_contacts_tool,
    "contacts.people.search": build_search_contacts_tool,
    "http.request": build_call_api_tool,
}


def connection_tools(
    connection: IntegrationConnection,
    *,
    invoke: Callable[..., Any] = integration_service.invoke,
) -> list[Callable[..., Any]]:
    """Bind approved operations to exactly one connection, with no routing input."""
    if connection.kind != "integration" or connection.state != "running":
        return []
    tools: list[Callable[..., Any]] = []
    for operation_id, builder in _BUILDERS.items():
        if operation_id in connection.operation_grants:
            tools.append(_bound_native(connection, operation_id, builder, invoke))
    tools.extend(
        build_mcp_tool(connection, operation, invoke)
        for operation in connection.discovered_operations
        if operation.id in connection.operation_grants and operation.unavailable_reason is None
    )
    return tools


def _bound_native(
    connection: IntegrationConnection,
    operation_id: str,
    builder: ToolBuilder,
    invoke: Callable[..., Any],
) -> SchemaTool:
    tool = builder([connection.id], invoke)
    schema = callable_to_json_schema(tool)["function"]
    parameters = schema["parameters"]
    parameters["properties"].pop("integration_id", None)
    parameters["required"] = [key for key in parameters.get("required", []) if key != "integration_id"]
    suffix = hashlib.sha256(f"{connection.id}\0{operation_id}".encode()).hexdigest()[:16]

    async def call(arguments: dict[str, Any]) -> Any:
        if "integration_id" in arguments:
            raise ValueError("Connection routing cannot be overridden")
        return await tool(integration_id=connection.id, **arguments)

    return SchemaTool(
        f"{tool.__name__[:42]}_{suffix}",
        f"{schema['description']}\nConnection: {connection.label or connection.slug}.",
        parameters, call,
    )


__all__ = ["connection_tools"]
