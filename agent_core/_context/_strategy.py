"""Generic context strategy contract implemented by applications."""

from typing import Protocol, TypeVar

from ._history import History
from ._models import ContextStats

HistoryT_contra = TypeVar("HistoryT_contra", bound=History, contravariant=True)


class ContextStrategy(Protocol[HistoryT_contra]):
    """Interface for context management strategies."""

    def should_apply(self, history: HistoryT_contra, stats: ContextStats) -> bool:
        """Whether this strategy needs to act given the current state."""
        ...

    async def apply(self, history: HistoryT_contra, stats: ContextStats) -> None:
        """Mutate *history* to reduce context usage."""
        ...
