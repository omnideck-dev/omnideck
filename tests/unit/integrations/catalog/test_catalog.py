from __future__ import annotations

import pytest

from brokering import OPERATIONS_BY_GROUP, BrokerDriver, IntegrationCatalogEntry, model_provider_catalog
from brokering import build_integration_catalog, integration_catalog


def test_catalogs_are_separated_by_domain_type() -> None:
    assert all(isinstance(entry, IntegrationCatalogEntry) for entry in integration_catalog().values())
    assert not any(isinstance(entry, IntegrationCatalogEntry) for entry in model_provider_catalog().values())
    assert set(integration_catalog()).isdisjoint(model_provider_catalog())


def test_catalog_entries_can_share_one_driver() -> None:
    assert integration_catalog()["icloud"].driver is integration_catalog()["gmail"].driver


def test_model_providers_have_no_operations() -> None:
    for entry in model_provider_catalog().values():
        assert entry.resolve_operations(frozenset({"anything"})) == frozenset()


def test_google_remote_scopes_bound_available_operations() -> None:
    entry = integration_catalog()["google_workspace"]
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
    google = integration_catalog()["google_workspace"]
    assert {group.id for group in google.operation_groups} == {
        "email",
        "calendar",
        "drive",
        "contacts",
    }
    assert integration_catalog()["http"].operation_groups == ()


@pytest.mark.parametrize("scopes", [frozenset(), frozenset({"unknown-scope"})])
def test_unknown_or_missing_scopes_do_not_offer_google_operations(scopes) -> None:
    assert integration_catalog()["google_workspace"].resolve_operations(scopes) == frozenset()


def test_test_integration_is_excluded_unless_explicitly_enabled() -> None:
    production_catalog = build_integration_catalog(include_test_integrations=False)
    test_catalog = build_integration_catalog(include_test_integrations=True)

    assert "test" not in production_catalog
    assert test_catalog["test"].resolve_operations() == OPERATIONS_BY_GROUP["test"]
    assert test_catalog["test"].driver_id == "test.fake"
