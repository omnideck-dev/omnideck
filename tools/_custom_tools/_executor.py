"""Local execution of custom tools."""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
import subprocess
from pathlib import Path

from ._registry import CustomToolDefinition

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT: float = 300.0
_INSTALL_TIMEOUT: float = 180.0


def _exec_sync(
    cmd: list[str],
    timeout: float,
) -> dict[str, object]:
    """Run cmd locally and return stdout/stderr/exit_code."""
    result = subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
    )
    stdout = result.stdout.decode("utf-8", errors="replace").strip() if result.stdout else None
    stderr = result.stderr.decode("utf-8", errors="replace").strip() if result.stderr else None
    return {"stdout": stdout, "stderr": stderr, "exit_code": result.returncode}


async def _ensure_dependencies(
    dependencies: list[str],
    language: str,
    installed: set[str],
) -> None:
    """Install the dependencies not in ``installed`` and add them to it."""
    missing = [pkg for pkg in dependencies if pkg not in installed]
    if not missing:
        return

    if language == "python":
        cmd = ["pip3", "install", *missing]
    else:
        cmd = ["npm", "install", "-g", *missing]

    logger.info("Installing dependencies: %s", missing)
    loop = asyncio.get_running_loop()
    try:
        # Install as root so packages are available system-wide.
        await asyncio.wait_for(
            loop.run_in_executor(None, lambda: _exec_sync(["sudo"] + cmd, _INSTALL_TIMEOUT)),
            timeout=_INSTALL_TIMEOUT,
        )
    except TimeoutError:
        logger.warning("Dependency install timed out after %s seconds", _INSTALL_TIMEOUT)
        return

    installed.update(missing)


async def execute_custom_tool(
    tool_def: CustomToolDefinition, arguments: dict[str, object], *, scripts_dir: Path, installed: set[str],
) -> dict[str, object]:
    """Execute a custom tool locally.

    Args:
        tool_def: The tool definition from the registry.
        arguments: Dict of argument name -> value.
        scripts_dir: The folder holding program scripts.
        installed: The packages already installed, updated with any this run installs.

    Returns:
        dict with stdout, stderr, exit_code.
    """
    if tool_def.dependencies:
        await _ensure_dependencies(tool_def.dependencies, tool_def.language, installed)

    loop = asyncio.get_running_loop()

    if tool_def.type == "command":
        cmd_str = tool_def.command_template
        for key, value in arguments.items():
            cmd_str = cmd_str.replace(f"{{{key}}}", shlex.quote(str(value)))
        exec_cmd = ["bash", "-c", cmd_str]

        try:
            result = await asyncio.wait_for(
                loop.run_in_executor(None, lambda: _exec_sync(exec_cmd, _DEFAULT_TIMEOUT)),
                timeout=_DEFAULT_TIMEOUT,
            )
        except TimeoutError:
            return {"stdout": None, "stderr": "Timed out after %ss" % _DEFAULT_TIMEOUT, "exit_code": 1}

    else:
        json_args = json.dumps(arguments)
        script_path = "%s/%s" % (scripts_dir, tool_def.script_filename)
        interpreter = "python3" if tool_def.language == "python" else "bash"
        cmd_str = "echo %s | %s %s" % (shlex.quote(json_args), interpreter, shlex.quote(script_path))
        exec_cmd = ["bash", "-c", cmd_str]

        try:
            result = await asyncio.wait_for(
                loop.run_in_executor(None, lambda: _exec_sync(exec_cmd, _DEFAULT_TIMEOUT)),
                timeout=_DEFAULT_TIMEOUT,
            )
        except TimeoutError:
            return {"stdout": None, "stderr": "Timed out after %ss" % _DEFAULT_TIMEOUT, "exit_code": 1}

    return result


__all__ = ["execute_custom_tool"]
