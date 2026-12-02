from integration_catalog import enabled_integrations

STANDARD = ["icloud", "gmail", "google_workspace", "http"]


def test_standard_integrations_are_always_enabled() -> None:
    assert list(enabled_integrations(test_integrations=False, external_url=None)) == STANDARD


def test_test_integration_is_added_when_turned_on() -> None:
    assert list(enabled_integrations(test_integrations=True, external_url=None)) == [*STANDARD, "test"]


def test_slack_and_custom_mcp_are_added_with_an_external_url() -> None:
    assert list(enabled_integrations(test_integrations=False, external_url="https://omnideck.test")) == [
        *STANDARD, "slack", "mcp",
    ]
