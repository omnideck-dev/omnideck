import pytest

from tests.unit.agent_runtime.support import Stores, make_stores


@pytest.fixture
def stores(tmp_path) -> Stores:
    return make_stores(tmp_path)
