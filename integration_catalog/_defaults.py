"""Built-in tool-integration presets.

Definitions are shared across consumers. Runtime process state and user
credentials belong to the supervisor, not to this catalog.
"""

from __future__ import annotations

from ._catalog_types import IntegrationCatalogEntry, OperationDisplayGroup
from ._drivers import BrokerDriver, HostPathBinding
from ._operations import OPERATIONS_BY_GROUP
from ._slack import SLACK_MCP_PRESET

_MCP_DRIVER = BrokerDriver(
    id="remote.mcp",
    command=("python", "-m", "brokers._mcp_broker"),
    env_injection={"endpoint": "MCP_ENDPOINT", "access_token": "MCP_ACCESS_TOKEN"},
)

_EMAIL_DRIVER = BrokerDriver(
    id="native.email",
    command=("python", "-m", "brokers._email_broker"),
    env_injection={"email": "EMAIL_USER", "password": "EMAIL_PASS"},
    host_paths=(HostPathBinding(role="downloads", env_var="ATTACHMENTS_DIR", mode="write"),),
)

_GOOGLE_WORKSPACE_DRIVER = BrokerDriver(
    id="native.google_workspace",
    command=("python", "-m", "brokers._google_workspace_broker"),
    env_injection={
        "access_token": "OAUTH_ACCESS_TOKEN",
        "scopes": "OAUTH_SCOPES",
    },
    host_paths=(HostPathBinding(role="downloads", env_var="DOWNLOADS_DIR", mode="write"),),
)

_HTTP_DRIVER = BrokerDriver(
    id="native.http",
    command=("python", "-m", "brokers._http_broker"),
    env_injection={
        "base_url": "BASE_URL",
        "header_name": "AUTH_HEADER_NAME",
        "header_template": "AUTH_HEADER_TEMPLATE",
        "token": "TOKEN",
    },
    host_paths=(HostPathBinding(role="downloads", env_var="DOWNLOADS_DIR", mode="write"),),
)

_TEST_DRIVER = BrokerDriver(
    id="test.fake",
    command=("python", "-m", "brokers._test_broker"),
    env_injection={"token": "TEST_TOKEN"},
)

_EMAIL_GROUP = OperationDisplayGroup(
    id="email",
    title="Email",
    operation_ids=OPERATIONS_BY_GROUP["email"],
)
_CALENDAR_GROUP = OperationDisplayGroup(
    id="calendar",
    title="Calendar",
    operation_ids=OPERATIONS_BY_GROUP["calendar"],
)
_DRIVE_GROUP = OperationDisplayGroup(
    id="drive",
    title="Drive",
    operation_ids=OPERATIONS_BY_GROUP["drive"],
)
_CONTACTS_GROUP = OperationDisplayGroup(
    id="contacts",
    title="Contacts",
    operation_ids=OPERATIONS_BY_GROUP["contacts"],
)


_ICLOUD = IntegrationCatalogEntry(
    slug="icloud",
    title="iCloud",
    description="Email and calendar",
    category="Email & Calendar",
    driver=_EMAIL_DRIVER,
    operations=OPERATIONS_BY_GROUP["email"] | OPERATIONS_BY_GROUP["calendar"],
    operation_groups=(_EMAIL_GROUP, _CALENDAR_GROUP),
    driver_config={
        "IMAP_HOST": "imap.mail.me.com",
        "IMAP_PORT": "993",
        "SMTP_HOST": "smtp.mail.me.com",
        "SMTP_PORT": "587",
        "CALDAV_URL": "https://caldav.icloud.com",
    },
)

_GMAIL = IntegrationCatalogEntry(
    slug="gmail",
    title="Gmail",
    description="Email with an app password",
    category="Email & Calendar",
    driver=_EMAIL_DRIVER,
    operations=OPERATIONS_BY_GROUP["email"],
    operation_groups=(_EMAIL_GROUP,),
    driver_config={
        "IMAP_HOST": "imap.gmail.com",
        "IMAP_PORT": "993",
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": "587",
    },
)

_HTTP = IntegrationCatalogEntry(
    slug="http",
    title="Custom HTTP API",
    description="Any REST endpoint with a static token",
    category="Custom",
    driver=_HTTP_DRIVER,
    operations=OPERATIONS_BY_GROUP["http"],
)

_TEST_INTEGRATION = IntegrationCatalogEntry(
    slug="test",
    title="Test Integration",
    description="Deterministic local integration for development and testing",
    category="Development",
    driver=_TEST_DRIVER,
    operations=OPERATIONS_BY_GROUP["test"],
    driver_config={
        "TEST_EXPECTED_TOKEN": "omnideck-test-token",
        "TEST_INITIAL_VALUE": "initial value",
    },
)

_GOOGLE_WORKSPACE = IntegrationCatalogEntry(
    slug="google_workspace",
    title="Google Workspace",
    description="Gmail, Calendar, Drive, and Contacts",
    category="Productivity Suites",
    driver=_GOOGLE_WORKSPACE_DRIVER,
    operation_groups=(_EMAIL_GROUP, _CALENDAR_GROUP, _DRIVE_GROUP, _CONTACTS_GROUP),
    scope_operations={
        "https://www.googleapis.com/auth/gmail.readonly": frozenset(
            {
                "email.mailboxes.list",
                "email.messages.list",
                "email.messages.search",
                "email.messages.get",
                "email.attachments.download",
            }
        ),
        "https://www.googleapis.com/auth/gmail.modify": OPERATIONS_BY_GROUP["email"],
        "https://www.googleapis.com/auth/calendar.readonly": frozenset(
            {
                "calendar.calendars.list",
                "calendar.events.list",
                "calendar.events.search",
            }
        ),
        "https://www.googleapis.com/auth/calendar.events": OPERATIONS_BY_GROUP["calendar"],
        "https://www.googleapis.com/auth/drive.readonly": frozenset(
            {
                "drive.files.list",
                "drive.files.search",
                "drive.files.get_metadata",
                "drive.files.export",
            }
        ),
        "https://www.googleapis.com/auth/drive.file": OPERATIONS_BY_GROUP["drive"],
        "https://www.googleapis.com/auth/contacts.readonly": OPERATIONS_BY_GROUP["contacts"],
    },
)


_STANDARD_INTEGRATIONS: tuple[IntegrationCatalogEntry, ...] = (
    _ICLOUD,
    _GMAIL,
    _GOOGLE_WORKSPACE,
    _HTTP,
)

_SLACK_MCP = IntegrationCatalogEntry(
    slug="slack",
    title="Slack",
    description="Search and work with your Slack workspace",
    category="Communication",
    driver=_MCP_DRIVER,
    mcp_preset=SLACK_MCP_PRESET,
)

_CUSTOM_MCP = IntegrationCatalogEntry(
    slug="mcp",
    title="MCP server",
    description="Connect tools from a remote service",
    category="Custom",
    driver=_MCP_DRIVER,
)


def enabled_integrations(*, test_integrations: bool, external_url: str | None) -> dict[str, IntegrationCatalogEntry]:
    """Return the integrations a user can connect, keyed by slug.

    The test integration is offered only when test integrations are on. Slack
    and custom MCP are offered only when an external URL is set.
    """
    entries = list(_STANDARD_INTEGRATIONS)
    if test_integrations:
        entries.append(_TEST_INTEGRATION)
    if external_url:
        entries += [_SLACK_MCP, _CUSTOM_MCP]
    return {entry.slug: entry for entry in entries}
