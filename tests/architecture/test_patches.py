import ast
from pathlib import Path
import re

from tests.architecture.source_files import ROOT, python_files, resolve, top_packages, tree, where

PATCH = re.compile(
    r".+\.(set|del)(attr|item)"
    r"|((unittest\.)?mock\.|mocker\.)?patch(\.(object|dict|multiple))?"
    r"|(.+\.)?import_module|__import__"
)
DESKTOP = "feat/container-desktop-control deletes this file"
PATCH_EXCEPTIONS = {
    ("tests/unit/browser/core/test_document_selection.py", "Document"): DESKTOP,
    ("tests/integration/agent_runtime/test_browser_lifetimes.py", "item.browser.sessions"): DESKTOP,
    ("tests/integration/agent_runtime/test_browser_lifetimes.py", "item.host"): DESKTOP,
}


def _root(node: ast.AST) -> str:
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


def _our_code(module: str) -> bool:
    return module.split(".")[0] in top_packages() | {path.stem for path in ROOT.glob("*.py")}


def _origins(path: Path) -> dict[str, str]:
    origins = {node.name: "tests" for node in ast.walk(tree(path)) if isinstance(node, ast.ClassDef)}
    for node in ast.walk(tree(path)):
        if isinstance(node, ast.Import):
            origins.update({alias.asname or alias.name.split(".")[0]: alias.name for alias in node.names})
        elif isinstance(node, ast.ImportFrom):
            origins.update({alias.asname or alias.name: resolve(path, node) for alias in node.names})
    return origins


def _is_patch(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and bool(node.args) and bool(PATCH.fullmatch(ast.unparse(node.func)))


def _patched_targets(path: Path):
    origins = _origins(path)
    for node in ast.walk(tree(path)):
        if _is_patch(node):
            target = node.args[0]
            if isinstance(target, ast.Constant):
                allowed = not _our_code(str(target.value))
            else:
                origin = origins.get(_root(target))
                allowed = origin is not None and not _our_code(origin)
            if not allowed:
                yield node, ast.unparse(target)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and _our_code(origins.get(_root(target), "")):
                    yield node, ast.unparse(target)


def test_tests_do_not_patch_our_code():
    problems = []
    unused = set(PATCH_EXCEPTIONS)
    for path in python_files():
        if path.relative_to(ROOT).parts[0] != "tests":
            continue
        for node, target in _patched_targets(path):
            key = (str(path.relative_to(ROOT)), target)
            unused.discard(key)
            if key not in PATCH_EXCEPTIONS:
                problems.append(f"{where(path, node)}: {target}")
    assert problems == [], (
        "Tests patch only names they import from outside the app, or their own fakes. "
        "Pass app code a fake instead:\n" + "\n".join(problems)
    )
    assert sorted(unused) == [], f"Remove these from PATCH_EXCEPTIONS: {sorted(unused)}"
