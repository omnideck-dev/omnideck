from collections.abc import Iterator
import json
import re
import tomllib

from tests.architecture.source_files import ROOT

NODE_PACKAGES = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
EXACT_NODE = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?")
EXACT_PYTHON = re.compile(r"[A-Za-z0-9._-]+(\[[^\]]+\])?==[^\s*,;<>=!~]+(\s*;.*)?")
USES = re.compile(r"^\s*(?:-\s*)?[\"']?uses[\"']?\s*:\s*(.+?)\s*$", re.MULTILINE)
EXACT_ACTION = re.compile(r"\./\S*|[^\s@]+@[0-9a-f]{40} # v\d+(\.\d+)*")


def _node_ranges(name: str) -> list[str]:
    package = json.loads((ROOT / name).read_text())
    return [
        f"{name}: {dependency} {version}"
        for section in NODE_PACKAGES
        for dependency, version in package.get(section, {}).items()
        if not EXACT_NODE.fullmatch(version)
    ]


def _python_requirements() -> Iterator[str]:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    yield from config["build-system"]["requires"]
    yield from config["project"]["dependencies"]
    for groups in (config["project"].get("optional-dependencies", {}), config.get("dependency-groups", {})):
        for group in groups.values():
            yield from (requirement for requirement in group if isinstance(requirement, str))


def test_node_packages_have_exact_versions():
    problems = [*_node_ranges("server/ui/package.json"), *_node_ranges("desktop/package.json")]
    assert problems == [], "Give these packages an exact version:\n" + "\n".join(problems)


def test_python_packages_have_exact_versions():
    problems = [requirement for requirement in _python_requirements() if not EXACT_PYTHON.fullmatch(requirement)]
    assert problems == [], "Give these packages an exact version with ==:\n" + "\n".join(problems)


def test_actions_are_pinned_to_a_commit():
    problems = [
        f"{path.relative_to(ROOT)}: {action}"
        for path in sorted((ROOT / ".github").rglob("*.y*ml"))
        for action in USES.findall(path.read_text())
        if not EXACT_ACTION.fullmatch(action)
    ]
    assert problems == [], "Pin these actions to a full commit hash and name the version:\n" + "\n".join(problems)
