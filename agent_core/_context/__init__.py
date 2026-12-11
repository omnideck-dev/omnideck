"""Context management for the agent loop's history and compaction."""

from ._estimator import estimate_tokens
from ._history import History
from ._manager import ContextManager
from ._models import ContextStats
from ._strategy import ContextStrategy

__all__ = [
    "ContextManager",
    "ContextStats",
    "ContextStrategy",
    "History",
    "estimate_tokens",
]
