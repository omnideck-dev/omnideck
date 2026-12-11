"""Real catalog entries, as the app enables them."""

from integration_catalog import enabled_integrations

STANDARD_INTEGRATIONS = enabled_integrations(test_integrations=False, external_url=None)
EVERY_INTEGRATION = enabled_integrations(test_integrations=True, external_url="https://omnideck.test")
OPERATIONS_BY_GROUP = {
    **{group.id: group.operation_ids for group in EVERY_INTEGRATION["google_workspace"].operation_groups},
    **{slug: EVERY_INTEGRATION[slug].operations for slug in ("http", "test")},
}
