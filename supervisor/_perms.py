"""Vault file permissions.

Vault contents (``.master-key``, ``creds/*.{meta,enc}``) are readable only by
the broker UID. The agent (omnideck UID) cannot decrypt credentials even with
full filesystem access to the rest of the container.
"""

VAULT_FILE_MODE = 0o600
