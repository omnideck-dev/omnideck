import pytest

from tests.unit.tools.desktop.support import FakeDesktop, install_fake_desktop


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> FakeDesktop:
    return install_fake_desktop(monkeypatch)
