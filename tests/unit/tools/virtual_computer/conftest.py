from pathlib import Path

import pytest

from events import AgentEvent
from tools import VirtualComputer

from tests.unit.tools.vision_support import VisionProvider, vision_model


@pytest.fixture
def published() -> list[AgentEvent]:
    return []


@pytest.fixture
def computer(tmp_path: Path, published: list[AgentEvent]) -> VirtualComputer:
    return VirtualComputer(tmp_path, publish=published.append, vision=vision_model(tmp_path, VisionProvider()))
