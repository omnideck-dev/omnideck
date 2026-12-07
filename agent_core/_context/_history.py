"""The conversation history the agent loop reads and updates."""

from typing import Any, Protocol


class History(Protocol):
    """The model-facing message list for one agent, plus its system message."""

    @property
    def messages(self) -> list[dict[str, Any]]: ...

    def set_system_message(self, content: str) -> None: ...
