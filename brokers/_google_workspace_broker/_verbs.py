"""Verb dispatcher for the Google Workspace broker."""

from __future__ import annotations

import asyncio
import base64
import logging
import mimetypes
import secrets
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError

from broker_protocol import UNKNOWN_OUTCOME, RpcError
from brokers._common import (
    CalendarTarget,
    InvalidCalendarRef,
    OperationHandler,
    decode_event_ref,
    decode_series_ref,
    dispatch_granted_operation,
    encode_event_ref,
    encode_series_ref,
)
from brokers._google_workspace_broker._calendar_client import CalendarClient
from brokers._google_workspace_broker._contacts_client import ContactsClient
from brokers._google_workspace_broker._drive_client import DriveClient
from brokers._google_workspace_broker._gmail_client import GmailClient
from integration_catalog import OperationGrants

if TYPE_CHECKING:
    from googleapiclient._apis.calendar.v3 import Event
    from googleapiclient._apis.people.v1 import Person

logger = logging.getLogger(__name__)


class VerbDispatcher:
    """Route one RPC verb call to the right Google API client method."""

    def __init__(
        self,
        creds: Credentials,
        *,
        operation_grants: OperationGrants,
        downloads_dir: Path,
    ) -> None:
        self._operation_grants = operation_grants
        self._downloads_dir = downloads_dir

        self._handlers: dict[str, OperationHandler] = {}
        scopes = set(creds.scopes or ())
        if scopes & {
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/drive.file",
        }:
            drive = DriveClient(creds)
            self._handlers |= {
                "drive.files.list": partial(self._handle_list_drive_files, drive),
                "drive.files.search": partial(self._handle_search_drive_files, drive),
                "drive.files.get_metadata": partial(self._handle_get_drive_file_metadata, drive),
                "drive.files.export": partial(self._handle_export_drive_file, drive),
                "drive.files.upload": partial(self._handle_upload_drive_file, drive),
                "drive.folders.create": partial(self._handle_create_drive_folder, drive),
                "drive.files.update": partial(self._handle_update_drive_file, drive),
                "drive.files.trash": partial(self._handle_trash_drive_file, drive),
                "drive.files.share": partial(self._handle_share_drive_file, drive),
            }
        if scopes & {
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/calendar.events",
        }:
            calendar = CalendarClient(creds)
            self._handlers |= {
                "calendar.calendars.list": partial(self._handle_list_calendars, calendar),
                "calendar.events.list": partial(self._handle_list_events, calendar),
                "calendar.events.search": partial(self._handle_search_events, calendar),
                "calendar.events.create": partial(self._handle_create_event, calendar),
                "calendar.events.update": partial(self._handle_update_event, calendar),
                "calendar.events.delete": partial(self._handle_delete_event, calendar),
                "calendar.series.update": partial(self._handle_update_event_series, calendar),
                "calendar.series.delete": partial(self._handle_delete_event_series, calendar),
            }
        if scopes & {
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.modify",
        }:
            gmail = GmailClient(creds)
            self._handlers |= {
                "email.mailboxes.list": partial(self._handle_list_mailboxes, gmail),
                "email.messages.list": partial(self._handle_list_messages, gmail),
                "email.messages.search": partial(self._handle_search_messages, gmail),
                "email.messages.get": partial(self._handle_fetch_message, gmail),
                "email.attachments.download": partial(self._handle_fetch_attachment, gmail),
                "email.messages.send": partial(self._handle_send_message, gmail),
                "email.messages.move": partial(self._handle_move_messages, gmail),
            }
        if "https://www.googleapis.com/auth/contacts.readonly" in scopes:
            contacts = ContactsClient(creds)
            self._handlers |= {
                "contacts.people.list": partial(self._handle_list_contacts, contacts),
                "contacts.people.search": partial(self._handle_search_contacts, contacts),
            }

    def replace_operation_grants(self, grants: OperationGrants) -> None:
        """Install a supervisor-provided allowlist for subsequent calls."""
        self._operation_grants = grants

    async def dispatch(self, operation_id: str, args: dict[str, Any]) -> dict[str, Any]:
        """Entry point called by the RPC layer for every incoming frame."""
        try:
            return await dispatch_granted_operation(
                operation_id, args, operation_grants=self._operation_grants, handlers=self._handlers,
            )
        except RefreshError as exc:
            # Access-only credentials cannot refresh in this process. Google
            # auth raises here when its HTTP transport encounters a 401.
            raise RpcError("AUTH", "Google rejected the access token.") from exc
        except RpcError:
            raise
        except Exception as exc:
            raise RpcError("UPSTREAM", f"Google did not return a confirmed result. {UNKNOWN_OUTCOME}") from exc

    # --- Drive handlers ------------------------------------------------------

    async def _handle_list_drive_files(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        folder_id = args.get("folder_id") or "root"
        limit = _require_int(args, "limit", default=50)
        try:
            result = await asyncio.to_thread(drive.list_files, folder_id, limit)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"files": result["files"], "incomplete": result["incomplete"]}

    async def _handle_search_drive_files(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        query = _require_str(args, "query")
        limit = _require_int(args, "limit", default=30)
        try:
            result = await asyncio.to_thread(drive.search_files, query, limit)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"files": result["files"], "incomplete": result["incomplete"]}

    async def _handle_get_drive_file_metadata(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        file_id = _require_str(args, "file_id")
        try:
            meta = await asyncio.to_thread(drive.get_file_metadata, file_id)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"file": meta}

    async def _handle_export_drive_file(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        file_id = _require_str(args, "file_id")
        try:
            content, filename, mime_type = await asyncio.to_thread(
                drive.export_file, file_id,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        path = _write_download(self._downloads_dir, content, filename)
        return {
            "path": str(path),
            "filename": filename,
            "mime_type": mime_type,
            "size": len(content),
        }

    async def _handle_upload_drive_file(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        name = _require_str(args, "name")
        data_b64 = _require_str(args, "data_b64")
        mime_type = _require_str(args, "mime_type")
        parent_id = args.get("parent_id") or None
        try:
            content = base64.b64decode(data_b64)
        except Exception as exc:
            raise RpcError("BAD_REQUEST", f"invalid base64 in data_b64: {exc}") from exc
        try:
            result = await asyncio.to_thread(
                drive.upload_file, name, content, mime_type, parent_id,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"file": result}

    async def _handle_create_drive_folder(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        name = _require_str(args, "name")
        parent_id = args.get("parent_id") or None
        try:
            result = await asyncio.to_thread(
                drive.create_folder, name, parent_id,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"file": result}

    async def _handle_update_drive_file(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        file_id = _require_str(args, "file_id")
        name = args.get("name") or None
        data_b64 = args.get("data_b64") or None
        mime_type = args.get("mime_type") or None
        if name is None and data_b64 is None:
            raise RpcError("BAD_REQUEST", "update requires 'name' and/or 'data_b64'")
        content: bytes | None = None
        if data_b64 is not None:
            try:
                content = base64.b64decode(data_b64)
            except Exception as exc:
                raise RpcError("BAD_REQUEST", f"invalid base64 in data_b64: {exc}") from exc
        try:
            result = await asyncio.to_thread(
                drive.update_file, file_id, content, mime_type, name,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"file": result}

    async def _handle_trash_drive_file(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        file_id = _require_str(args, "file_id")
        try:
            result = await asyncio.to_thread(drive.trash_file, file_id)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"file": result}

    async def _handle_share_drive_file(self, drive: DriveClient, args: dict[str, Any]) -> dict[str, Any]:
        file_id = _require_str(args, "file_id")
        role = _require_str(args, "role")
        share_type = _require_str(args, "type")
        if role not in ("reader", "commenter", "writer"):
            raise RpcError("BAD_REQUEST", f"role must be reader, commenter, or writer (got {role!r})")
        if share_type not in ("user", "group", "domain", "anyone"):
            raise RpcError("BAD_REQUEST", f"type must be user, group, domain, or anyone (got {share_type!r})")
        email = args.get("email") or None
        if share_type in ("user", "group") and not email:
            raise RpcError("BAD_REQUEST", f"'email' required when type is {share_type!r}")
        try:
            result = await asyncio.to_thread(
                drive.share_file, file_id, role, share_type, email,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"permission": result}

    # --- Calendar handlers ---------------------------------------------------

    async def _handle_list_calendars(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        try:
            items = await asyncio.to_thread(calendar.list_calendars)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        calendars = [
            {"name": c.get("summary", "(unnamed)"), "calendar_ref": c["id"]}
            for c in items
            if "id" in c
        ]
        return {"calendars": calendars}

    async def _handle_list_events(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        calendar_ref = _require_str(args, "calendar_ref")
        days_forward = _require_int(args, "days_forward", default=30)
        days_back = _require_int(args, "days_back", default=0)
        limit = _require_int(args, "limit", default=50)
        try:
            items, cal_name = await asyncio.to_thread(
                calendar.list_events,
                calendar_ref,
                days_forward=days_forward,
                days_back=days_back,
                limit=limit,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        events = [_wire_event(e, calendar_ref) for e in items]
        result: dict[str, Any] = {"events": events}
        if cal_name:
            result["calendar_name"] = cal_name
        return result

    async def _handle_search_events(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        """Search expanded occurrences while preserving opaque mutation refs."""
        calendar_ref = _require_str(args, "calendar_ref")
        query = _require_str(args, "query")
        days_forward = _require_int(args, "days_forward", default=365)
        days_back = _require_int(args, "days_back", default=0)
        limit = _require_int(args, "limit", default=50)
        try:
            items, cal_name = await asyncio.to_thread(
                calendar.search_events,
                calendar_ref,
                query,
                days_forward=days_forward,
                days_back=days_back,
                limit=limit,
            )
        except ValueError as exc:
            raise RpcError("BAD_REQUEST", str(exc)) from exc
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        result: dict[str, Any] = {
            "events": [_wire_event(e, calendar_ref) for e in items],
        }
        if cal_name:
            result["calendar_name"] = cal_name
        return result

    async def _handle_create_event(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        calendar_ref = _require_str(args, "calendar_ref")
        summary = _require_str(args, "summary")
        start = _require_str(args, "start")
        end = _require_str(args, "end")
        description = args.get("description") or None
        location = args.get("location") or None
        attendees = args.get("attendees") or None
        recurrence_rule = args.get("recurrence_rule") or None
        time_zone = args.get("time_zone") or None
        if attendees is not None and not isinstance(attendees, list):
            raise RpcError("BAD_REQUEST", "'attendees' must be a list of email addresses")
        if recurrence_rule is not None and not isinstance(recurrence_rule, str):
            raise RpcError("BAD_REQUEST", "'recurrence_rule' must be a string")
        if time_zone is not None and not isinstance(time_zone, str):
            raise RpcError("BAD_REQUEST", "'time_zone' must be a string")
        try:
            event = await asyncio.to_thread(
                calendar.create_event,
                calendar_ref, summary, start, end,
                description=description,
                location=location,
                attendees=attendees,
                recurrence_rule=recurrence_rule,
                time_zone=time_zone,
            )
        except ValueError as exc:
            raise RpcError("BAD_REQUEST", str(exc)) from exc
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"event": _wire_event(event, calendar_ref)}

    async def _handle_update_event(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        event_ref = _require_str(args, "event_ref")
        target = _decode_google_ref(event_ref, series=False)
        changes = _calendar_changes(args)
        try:
            event = await asyncio.to_thread(
                calendar.update_event,
                target.calendar_ref, target.event_id, **changes,
            )
        except ValueError as exc:
            raise RpcError("BAD_REQUEST", str(exc)) from exc
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"event": _wire_event(event, target.calendar_ref)}

    async def _handle_delete_event(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        event_ref = _require_str(args, "event_ref")
        target = _decode_google_ref(event_ref, series=False)
        try:
            await asyncio.to_thread(
                calendar.delete_event, target.calendar_ref, target.event_id,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"deleted": True}

    async def _handle_update_event_series(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        series_ref = _require_str(args, "series_ref")
        target = _decode_google_ref(series_ref, series=True)
        changes = _calendar_changes(args, include_recurrence=True)
        try:
            event = await asyncio.to_thread(
                calendar.update_event,
                target.calendar_ref, target.event_id, **changes,
            )
        except ValueError as exc:
            raise RpcError("BAD_REQUEST", str(exc)) from exc
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {
            "event": _wire_event(event, target.calendar_ref),
            "series_ref": series_ref,
        }

    async def _handle_delete_event_series(self, calendar: CalendarClient, args: dict[str, Any]) -> dict[str, Any]:
        series_ref = _require_str(args, "series_ref")
        target = _decode_google_ref(series_ref, series=True)
        try:
            await asyncio.to_thread(
                calendar.delete_event, target.calendar_ref, target.event_id,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"deleted": True}

    # --- Gmail handlers ------------------------------------------------------

    async def _handle_list_mailboxes(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        try:
            labels = await asyncio.to_thread(gmail.list_labels)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        mailboxes = [
            {"name": lab.get("name", ""), "attrs": [lab.get("type", "")]}
            for lab in labels
            if lab.get("name")
        ]
        return {"mailboxes": mailboxes}

    async def _handle_list_messages(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        folder = _require_str(args, "folder")
        limit = _require_int(args, "limit", default=20)
        try:
            headers = await asyncio.to_thread(gmail.list_messages, folder, limit)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        for h in headers:
            h["folder"] = folder
        return {"headers": headers}

    async def _handle_search_messages(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        folder = _require_str(args, "folder")
        query = _require_str(args, "query")
        limit = _require_int(args, "limit", default=20)
        try:
            headers = await asyncio.to_thread(
                gmail.search_messages, query, folder, limit,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        for h in headers:
            h["folder"] = folder
        return {"headers": headers}

    async def _handle_fetch_message(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        folder = args.get("folder", "")
        uid = _require_str(args, "uid")
        try:
            message = await asyncio.to_thread(gmail.get_message, uid)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        message["header"]["folder"] = folder
        return {"message": message}

    async def _handle_fetch_attachment(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        uid = _require_str(args, "uid")
        attachment_id = _require_str(args, "attachment_id")
        try:
            content, filename, mime_type = await asyncio.to_thread(
                gmail.get_attachment, uid, attachment_id,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc

        if not filename:
            ext = mimetypes.guess_extension(mime_type) or ""
            filename = f"attachment_{secrets.token_hex(4)}{ext}"
        path = _write_download(self._downloads_dir, content, filename)
        return {
            "path": str(path),
            "filename": filename,
            "mime_type": mime_type,
            "size": len(content),
        }

    async def _handle_send_message(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        to = _require_str_list(args, "to")
        subject = _require_str(args, "subject")
        body = _require_str(args, "body")
        attachments = args.get("attachments") or None
        if attachments is not None and not isinstance(attachments, list):
            raise RpcError("BAD_REQUEST", "'attachments' must be a list")
        try:
            message_id = await asyncio.to_thread(
                gmail.send_message, to, subject, body, attachments,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"sent": True, "message_id": message_id}

    async def _handle_move_messages(self, gmail: GmailClient, args: dict[str, Any]) -> dict[str, Any]:
        folder = _require_str(args, "folder")
        uids = _require_str_list(args, "uids")
        dest_folder = _require_str(args, "dest_folder")
        if not uids:
            raise RpcError("BAD_REQUEST", "'uids' must not be empty")
        if len(uids) > 200:
            raise RpcError(
                "BAD_REQUEST",
                f"cannot move more than 200 messages per call (got {len(uids)})",
            )
        try:
            await asyncio.to_thread(
                gmail.move_messages, folder, uids, dest_folder,
            )
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"moved": True}

    # --- Contacts handlers ---------------------------------------------------

    async def _handle_list_contacts(self, contacts: ContactsClient, args: dict[str, Any]) -> dict[str, Any]:
        limit = _require_int(args, "limit", default=50)
        try:
            people = await asyncio.to_thread(contacts.list_contacts, limit)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"contacts": [_flatten_contact(p) for p in people]}

    async def _handle_search_contacts(self, contacts: ContactsClient, args: dict[str, Any]) -> dict[str, Any]:
        query = _require_str(args, "query")
        limit = _require_int(args, "limit", default=20)
        try:
            people = await asyncio.to_thread(contacts.search_contacts, query, limit)
        except HttpError as exc:
            raise _wrap_http_error(exc) from exc
        return {"contacts": [_flatten_contact(p) for p in people]}


# --- helpers -----------------------------------------------------------------


def _require_str(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value:
        raise RpcError("BAD_REQUEST", f"{key!r} required (non-empty string)")
    return value


def _require_str_list(args: dict[str, Any], key: str) -> list[str]:
    """Require ``key`` to be a non-empty JSON array of non-empty strings."""
    value = args.get(key)
    if not isinstance(value, list) or not value:
        raise RpcError("BAD_REQUEST", f"{key!r} required (non-empty array of strings)")
    if not all(isinstance(v, str) and v for v in value):
        raise RpcError("BAD_REQUEST", f"{key!r} must contain non-empty strings")
    return list(value)


def _require_int(args: dict[str, Any], key: str, *, default: int) -> int:
    value: object = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise RpcError("BAD_REQUEST", f"{key!r} must be an integer")
    return value


def _wrap_http_error(exc: HttpError) -> RpcError:
    status = exc.resp.status if exc.resp else 500
    if status == 404:
        return RpcError("NOT_FOUND", f"Google could not find the requested resource. {UNKNOWN_OUTCOME}")
    if status == 401:
        return RpcError("AUTH", "Google rejected the access token.")
    if status == 403:
        return RpcError("UPSTREAM", f"Google denied the request. Check provider permissions and limits. {UNKNOWN_OUTCOME}")
    return RpcError("UPSTREAM", f"Google returned HTTP {status}. {UNKNOWN_OUTCOME}")


def _write_download(dir_path: Path, payload: bytes, filename: str) -> Path:
    """Write downloaded content to disk, deduplicating collisions."""
    dir_path.mkdir(parents=True, exist_ok=True)
    dest = dir_path / filename
    if dest.exists():
        stem = dest.stem
        suffix = dest.suffix
        dest = dir_path / f"{stem}_{secrets.token_hex(4)}{suffix}"
    dest.write_bytes(payload)
    dest.chmod(0o640)
    return dest


def _wire_event(e: Event, calendar_ref: str) -> dict[str, Any]:
    """Flatten a Google event while hiding provider IDs behind opaque refs."""
    start_block = e.get("start", {})
    end_block = e.get("end", {})
    event_id = e.get("id", "")
    series_id = e.get("recurringEventId")
    is_recurring = bool(series_id or e.get("recurrence"))
    result: dict[str, Any] = {
        "event_ref": encode_event_ref(
            provider="google",
            calendar_ref=calendar_ref,
            event_id=event_id,
        ),
        "summary": e.get("summary", ""),
        "start": start_block.get("dateTime") or start_block.get("date", ""),
        "end": end_block.get("dateTime") or end_block.get("date", ""),
        "location": e.get("location", ""),
        "description": e.get("description", ""),
        "is_recurring": is_recurring,
    }
    if is_recurring:
        result["series_ref"] = encode_series_ref(
            provider="google",
            calendar_ref=calendar_ref,
            event_id=series_id or event_id,
        )
    return result


def _decode_google_ref(value: str, *, series: bool) -> CalendarTarget:
    try:
        if series:
            return decode_series_ref(value, provider="google")
        return decode_event_ref(value, provider="google")
    except InvalidCalendarRef as exc:
        raise RpcError("BAD_REQUEST", str(exc)) from exc


def _calendar_changes(
    args: dict[str, Any], *, include_recurrence: bool = False,
) -> dict[str, Any]:
    changes = {
        "summary": args.get("summary") if "summary" in args else None,
        "start": args.get("start") if "start" in args else None,
        "end": args.get("end") if "end" in args else None,
        "description": args.get("description") if "description" in args else None,
        "location": args.get("location") if "location" in args else None,
        "attendees": args.get("attendees") if "attendees" in args else None,
    }
    if include_recurrence:
        changes["recurrence_rule"] = (
            args.get("recurrence_rule") if "recurrence_rule" in args else None
        )
        changes["time_zone"] = args.get("time_zone") if "time_zone" in args else None
        if any(
            isinstance(value := changes[field], str) and "T" in value
            for field in ("start", "end")
        ) and changes["time_zone"] is None:
            raise RpcError(
                "BAD_REQUEST", "time_zone is required when changing a timed recurring series",
            )
    for field in (
        "summary", "start", "end", "description", "location", "recurrence_rule", "time_zone",
    ):
        if field not in changes:
            continue
        value = changes[field]
        if value is not None and not isinstance(value, str):
            raise RpcError("BAD_REQUEST", f"{field!r} must be a string")
    attendees = changes["attendees"]
    if attendees is not None and (
        not isinstance(attendees, list)
        or any(not isinstance(address, str) for address in attendees)
    ):
        raise RpcError("BAD_REQUEST", "'attendees' must be a list of email addresses")
    if not any(value is not None for value in changes.values()):
        raise RpcError("BAD_REQUEST", "update requires at least one field to change")
    return changes


def _flatten_contact(person: Person) -> dict[str, Any]:
    """Flatten a People API person resource to a simple dict."""
    names = person.get("names", [])
    name = names[0].get("displayName", "") if names else ""
    emails = [
        e.get("value", "") for e in person.get("emailAddresses", [])
        if e.get("value")
    ]
    phones = [
        p.get("value", "") for p in person.get("phoneNumbers", [])
        if p.get("value")
    ]
    orgs = person.get("organizations", [])
    org = orgs[0].get("name", "") if orgs else ""
    title = orgs[0].get("title", "") if orgs else ""
    return {
        "name": name,
        "emails": emails,
        "phones": phones,
        "organization": org,
        "title": title,
    }
