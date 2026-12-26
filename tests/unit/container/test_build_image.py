import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[3]
FAKE_ENGINE = """#!/bin/sh
if [ "$1" = --version ]; then
    echo "$(basename "$0") version 28.0.0"
else
    printf '%s|%s' "${BUILDX_BUILDER-unset}" "$*" > "$CAPTURE_PATH"
fi
"""


@pytest.mark.unit
@pytest.mark.parametrize("engine", ["docker", "podman"])
def test_local_build_uses_the_engine_without_buildx(engine: str, tmp_path: Path):
    fake = tmp_path / engine
    fake.write_text(FAKE_ENGINE)
    fake.chmod(0o755)
    captured = tmp_path / "captured"
    env = os.environ | {
        "BUILDX_BUILDER": "remote-builder",
        "CAPTURE_PATH": str(captured),
        "CONTAINER_ENGINE": engine,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
    }

    subprocess.run(["just", "_build-image", "omnideck:test"], cwd=ROOT, env=env, capture_output=True, check=True)

    builder, _, command = captured.read_text().partition("|")
    assert command == "build -f container/Dockerfile -t omnideck:test ."
    if engine == "docker":
        assert builder == "unset"
