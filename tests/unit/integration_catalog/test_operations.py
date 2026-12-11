from __future__ import annotations

from integration_catalog import is_native_operation, operation_descriptors
from tests.catalog_entries import OPERATIONS_BY_GROUP


def test_every_native_operation_has_display_metadata() -> None:
    operation_ids = frozenset().union(*OPERATIONS_BY_GROUP.values())
    descriptors = operation_descriptors(operation_ids)
    assert [descriptor["id"] for descriptor in descriptors] == sorted(operation_ids)
    assert all(descriptor["title"] and descriptor["description"] for descriptor in descriptors)


def test_operation_lookup_accepts_only_canonical_ids() -> None:
    assert is_native_operation("email.messages.search")
    assert not is_native_operation("search_messages")
    assert not is_native_operation("unknown")


def test_public_operation_descriptors_keep_their_existing_shape() -> None:
    assert operation_descriptors({"email.mailboxes.list"}) == [
        {
            "id": "email.mailboxes.list",
            "title": "List email folders",
            "description": "List the folders in an email account.",
        }
    ]
