"""Data migrations for on-disk state.

The container bootstrap supplies explicit application and vault directories
before either service starts. Completed migrations are tracked in the
application state's migration ledger.
"""

from ._bootstrap import bootstrap
from ._runner import run_migrations
from ._016_connection_tool_categories import LEGACY
from ._welcome_constants import WELCOME_CONVERSATION_ID, WELCOME_DASHBOARD_FILENAME

__all__ = [
    "LEGACY",
    "WELCOME_CONVERSATION_ID",
    "WELCOME_DASHBOARD_FILENAME",
    "bootstrap",
    "run_migrations",
]
