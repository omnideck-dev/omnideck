"""Vault transformations registered by the single startup migration runner."""

from ._001_operation_grants import migrate

__all__ = [
    "migrate",
]
