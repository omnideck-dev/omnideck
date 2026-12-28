"""The user's desktop and the agent tools that control it."""

from __future__ import annotations

from events import Publish
from settings import DesktopConfig
from tools._desktop._tools import DesktopTools
from utility_models import VisionModel


class Desktop(DesktopTools):
    """The user's desktop environment and its agent tools.

    Args:
        config: The desktop's display and resolution.
        publish: Tells the user when the desktop is showing.
        vision: The vision model that describes the screen.
    """

    def __init__(self, config: DesktopConfig, *, publish: Publish, vision: VisionModel) -> None:
        self._config = config
        self._publish = publish
        self._vision = vision
