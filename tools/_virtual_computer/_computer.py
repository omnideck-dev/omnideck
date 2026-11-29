"""The virtual computer tools that need its home folder, the event publisher or the vision model."""

from __future__ import annotations

from pathlib import Path

from providers import VisionModel
from tools._events import Publish
from tools._virtual_computer._describe_image import DescribeImageTool
from tools._virtual_computer._file_output import SendFileTool
from tools._virtual_computer._play_audio import PlayAudioTool
from tools._virtual_computer._run_bash_cmd import RunBashCmdTool


class VirtualComputer(RunBashCmdTool, SendFileTool, PlayAudioTool, DescribeImageTool):
    """The agent's tools for one virtual computer.

    Args:
        home_dir: The virtual computer's home folder. Commands run there and only files under it can be sent.
        publish: Sends the terminal, file and audio events to the user.
        vision: The vision model that describes images.
    """

    def __init__(self, home_dir: Path, *, publish: Publish, vision: VisionModel) -> None:
        self._home_dir = home_dir
        self._publish = publish
        self._vision = vision
