from __future__ import annotations

from dataclasses import replace

from integration_catalog import IntegrationCatalogEntry
from tests.catalog_entries import STANDARD_INTEGRATIONS
from tests.integration.integrations.fixtures.fake_email import FakeEmail


def make_fake_email_catalog(fake: FakeEmail) -> dict[str, IntegrationCatalogEntry]:
    return {
        "icloud": replace(
            STANDARD_INTEGRATIONS["icloud"],
            driver_config={
                "IMAP_HOST": fake.imap_host,
                "IMAP_PORT": str(fake.imap_port),
                "SMTP_HOST": fake.smtp_host,
                "SMTP_PORT": str(fake.smtp_port),
                "IMAP_TLS": "false",
                "SMTP_STARTTLS": "false",
            },
        ),
    }
