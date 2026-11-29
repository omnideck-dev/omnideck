"""Policy tests for run_bash_cmd allow/deny validation."""

from __future__ import annotations

import pytest

from tools import VirtualComputer
from tools import virtual_computer as vc


class _Launched(Exception):
    pass


async def _refuse_launch(*_args, **_kwargs):
    raise _Launched


@pytest.fixture(autouse=True)
def _no_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("asyncio.create_subprocess_exec", _refuse_launch)


async def _allowed_by_policy(computer: VirtualComputer, cmd: str) -> bool:
    try:
        result = await computer.run_bash_cmd(cmd)
    except vc.RunBashCmdError:
        return True
    assert result.exit_code == 126
    assert result.stderr == "Command is not allowed by execution policy"
    return False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_denylist_blocks_http_server(computer: VirtualComputer) -> None:
    """http.server should be blocked by denylist."""
    assert not await _allowed_by_policy(computer, "python -m http.server 8000")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_allowlist_allows_echo(computer: VirtualComputer) -> None:
    """A harmless echo command should be allowed."""
    assert await _allowed_by_policy(computer, "echo policy-ok")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_npm_install_save_dev_allowed(computer: VirtualComputer) -> None:
    """'npm install --save-dev jest eslint' should not be blocked by dev deny pattern."""
    assert await _allowed_by_policy(computer, "npm install --save-dev jest eslint")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_uv_add_dev_pytest_allowed(computer: VirtualComputer) -> None:
    """'uv add --dev pytest' should be permitted by the policy."""
    assert await _allowed_by_policy(computer, "uv add --dev pytest")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_git_checkout_dev_allowed(computer: VirtualComputer) -> None:
    """'git checkout dev' should be allowed; 'dev' here is a branch name, not a dev server."""
    assert await _allowed_by_policy(computer, "git checkout dev")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_npm_test_watch_false_allowed(computer: VirtualComputer) -> None:
    """'npm test --watch=false' should be allowed since watch is explicitly disabled."""
    assert await _allowed_by_policy(computer, "npm test --watch=false")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_pip_install_package_with_serve_in_name_allowed(computer: VirtualComputer) -> None:
    """Installing packages with 'serve' in the name should be allowed."""
    assert await _allowed_by_policy(computer, "pip install waitress-serve")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_allow_pip_install_torch(computer: VirtualComputer) -> None:
    """Torch installs are allowed — inference runs in a separate container."""
    for cmd in (
        "pip install torch",
        "pip3 install torch",
        "pip install torchvision",
        "pip install torchaudio",
        "pip install torch-geometric",
        "pip install pytorch-lightning",
    ):
        assert await _allowed_by_policy(computer, cmd), f"Expected allow for: {cmd}"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_block_common_dev_starters(computer: VirtualComputer) -> None:
    """Ensure typical dev server starters are blocked."""
    for cmd in (
        "npm run dev",
        "pnpm dev",
        "yarn run dev",
        "bun dev",
        "vite dev",
        "next start",
    ):
        assert not await _allowed_by_policy(computer, cmd), f"Expected block for: {cmd}"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_empty_command_blocked(computer: VirtualComputer) -> None:
    """Empty or whitespace-only commands should be blocked."""
    assert not await _allowed_by_policy(computer, "")
    assert not await _allowed_by_policy(computer, "   ")
