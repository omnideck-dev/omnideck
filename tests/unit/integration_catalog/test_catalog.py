from __future__ import annotations

from dataclasses import replace

import pytest

from integration_catalog import IntegrationCatalogEntry, model_provider_catalog
from tests.catalog_entries import EVERY_INTEGRATION, OPERATIONS_BY_GROUP
from tests.catalog_entries import STANDARD_INTEGRATIONS as STANDARD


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
    entry = replace(STANDARD["http"], scope_operations={"scope-a": frozenset({"email.messages.search"})})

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
    assert EVERY_INTEGRATION["test"].resolve_operations() == {"test.value.get", "test.value.set"}
    assert EVERY_INTEGRATION["test"].driver_id == "test.fake"
    assert EVERY_INTEGRATION["slack"].driver_id == EVERY_INTEGRATION["mcp"].driver_id == "remote.mcp"
