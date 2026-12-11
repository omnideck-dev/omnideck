import ast
from fnmatch import fnmatch
from functools import cache
import io
from pathlib import Path
import re
import tokenize
import tomllib

from tests.architecture.source_files import ROOT, python_files

INLINE_EXEMPTION = re.compile(r"#\s*(ruff:\s*)?noqa:[^#]*\bBLE001\b")
BROAD = {"Exception", "BaseException"}
HOW_TO_FIX = (
    "Catch only the errors that can happen. If this code must catch every error, "
    "ask the user to add the file to the BLE001 list in ruff.toml."
)


def _checked_files() -> list[Path]:
    return [
        path
        for path in python_files()
        if path.relative_to(ROOT).parts[0] not in {"tests", "scripts", "repls"}
        and "tests" not in path.relative_to(ROOT).parts
    ]


@cache
def _allowed_patterns() -> tuple[str, ...]:
    ignores = tomllib.loads((ROOT / "ruff.toml").read_text())["lint"]["per-file-ignores"]
    return tuple(pattern for pattern, codes in ignores.items() if "BLE001" in codes)


def _allowed(path: Path) -> bool:
    relative = path.relative_to(ROOT).as_posix()
    return any(fnmatch(relative, pattern) for pattern in _allowed_patterns())


def _is_broad_suppress(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
    return name == "suppress" and any(isinstance(arg, ast.Name) and arg.id in BROAD for arg in node.args)


def test_no_inline_broad_catch_exemptions():
    problems = [
        f"{path.relative_to(ROOT)}:{token.start[0]}"
        for path in _checked_files()
        for token in tokenize.generate_tokens(io.StringIO(path.read_text()).readline)
        if token.type == tokenize.COMMENT and INLINE_EXEMPTION.search(token.string)
    ]
    assert problems == [], f"Remove these noqa: BLE001 comments. {HOW_TO_FIX}\n" + "\n".join(problems)


def test_suppress_exception_only_in_allowed_files():
    problems = [
        f"{path.relative_to(ROOT)}:{node.lineno}"
        for path in _checked_files()
        if not _allowed(path)
        for node in ast.walk(ast.parse(path.read_text()))
        if _is_broad_suppress(node)
    ]
    assert problems == [], f"These calls hide every error. {HOW_TO_FIX}\n" + "\n".join(problems)
