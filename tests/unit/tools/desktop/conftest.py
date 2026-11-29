import pytest

from events import AgentEvent
from tools import Desktop

from tests.unit.tools.desktop.support import FakeDesktop, install_fake_desktop, make_desktop


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> FakeDesktop:
    return install_fake_desktop(monkeypatch)


@pytest.fixture
def published() -> list[AgentEvent]:
    return []


@pytest.fixture
def desktop_tools(tmp_path, published) -> Desktop:
    return make_desktop(tmp_path, published=published)
