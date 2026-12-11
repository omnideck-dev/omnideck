"""Private input algorithms used by :class:`Document`."""

from ._keyboard import human_press_keys, human_type, human_type_text
from ._pointer import (
    human_click,
    human_click_at,
    human_double_click_at,
    human_drag,
    human_drag_at,
    human_press_and_hold,
    human_right_click_at,
)
from ._scroll import ScrollOutcome, human_scroll

__all__ = [
    "ScrollOutcome",
    "human_click",
    "human_click_at",
    "human_double_click_at",
    "human_drag",
    "human_drag_at",
    "human_press_and_hold",
    "human_press_keys",
    "human_right_click_at",
    "human_scroll",
    "human_type",
    "human_type_text",
]
