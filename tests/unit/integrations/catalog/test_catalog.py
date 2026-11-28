from __future__ import annotations

import pytest

from brokering import OPERATIONS_BY_GROUP, BrokerDriver, IntegrationCatalogEntry, model_provider_catalog
from brokering import CUSTOM_MCP, SLACK_MCP, STANDARD_INTEGRATIONS, TEST_INTEGRATION

STANDARD = {entry.slug: entry for entry in STANDARD_INTEGRATIONS}


def test_catalogs_are_separated_by_domain_type() -> None:
    assert all(isinstance(entry, IntegrationCatalogEntry) for entry in STANDARD.values())
    assert not any(isinstance(entry, IntegrationCatalogEntry) for entry in model_provider_catalog().values())
    assert set(STANDARD).isdisjoint(model_provider_catalog())


def test_catalog_entries_can_share_one_driver() -> None:
    assert STANDARD["icloud"].driver is STANDARD["gmail"].driver


def test_model_providers_have_no_operations() -> None:
    for entry in model_provider_catalog().values():
        assert entry.resolve_operations(frozenset({"anything"})) == frozenset()


def test_google_remote_scopes_bound_available_operations() -> None:
    entry = STANDARD["google_workspace"]
    readonly = entry.resolve_operations(
        frozenset({"https://www.googleapis.com/auth/gmail.readonly"})
    )
    assert "email.messages.search" in readonly
    assert "email.messages.send" not in readonly

    modify = entry.resolve_operations(
        frozenset({"https://www.googleapis.com/auth/gmail.modify"})
    )
    assert modify == OPERATIONS_BY_GROUP["email"]


def test_scope_mapping_adds_to_unconditional_operations() -> None:
    entry = IntegrationCatalogEntry(
        slug="mixed",
        title="Mixed",
        description="Mixed authorization",
        category="Test",
        driver=BrokerDriver(id="test", command=("true",)),
        operations=frozenset({"http.request"}),
        scope_operations={
            "scope-a": frozenset({"email.messages.search"}),
        },
    )

    assert entry.resolve_operations(frozenset({"scope-a"})) == frozenset(
        {
            "http.request",
            "email.messages.search",
        }
    )


def test_display_groups_are_optional_catalog_metadata() -> None:
    google = STANDARD["google_workspace"]
    assert {group.id for group in google.operation_groups} == {
        "email",
        "calendar",
        "drive",
        "contacts",
    }
    assert STANDARD["http"].operation_groups == ()


@pytest.mark.parametrize("scopes", [frozenset(), frozenset({"unknown-scope"})])
def test_unknown_or_missing_scopes_do_not_offer_google_operations(scopes) -> None:
    assert STANDARD["google_workspace"].resolve_operations(scopes) == frozenset()


def test_optional_entries_are_not_standard() -> None:
    assert {"test", "slack", "mcp"}.isdisjoint(STANDARD)
    assert TEST_INTEGRATION.resolve_operations() == OPERATIONS_BY_GROUP["test"]
    assert TEST_INTEGRATION.driver_id == "test.fake"
    assert SLACK_MCP.driver_id == CUSTOM_MCP.driver_id == "remote.mcp"
