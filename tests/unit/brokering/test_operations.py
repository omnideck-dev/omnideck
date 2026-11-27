from __future__ import annotations

from brokering import OPERATIONS_BY_GROUP, operation_descriptors, operation_for_id


def _all_operation_ids() -> list[str]:
    return [operation_id for ids in OPERATIONS_BY_GROUP.values() for operation_id in ids]


def test_native_operation_ids_are_unique_across_groups() -> None:
    ids = _all_operation_ids()
    assert len(ids) == len(set(ids))


def test_every_native_operation_has_display_metadata() -> None:
    for operation_id in _all_operation_ids():
        operation = operation_for_id(operation_id)
        assert operation is not None
        assert operation.id == operation_id
        assert operation.title
        assert operation.description


def test_operation_lookup_accepts_only_canonical_ids() -> None:
    assert operation_for_id("search_messages") is None
    assert operation_for_id("unknown") is None


def test_public_operation_descriptors_keep_their_existing_shape() -> None:
    assert operation_descriptors({"email.mailboxes.list"}) == [
        {
            "id": "email.mailboxes.list",
            "title": "List email folders",
            "description": "List the folders in an email account.",
        }
    ]
