"""Real catalog entries, as the app enables them."""

from integration_catalog import enabled_integrations

STANDARD_INTEGRATIONS = enabled_integrations(test_integrations=False, external_url=None)
EVERY_INTEGRATION = enabled_integrations(test_integrations=True, external_url="https://omnideck.test")
