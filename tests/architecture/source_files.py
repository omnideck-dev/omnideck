import ast
from functools import cache
import io
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
NOT_APP_CODE = {"tests", "scripts"}
UI = ROOT / "server" / "ui"
UI_SUFFIXES = (".js", ".jsx", ".mjs", ".ts", ".tsx", ".css")


def _listed(*patterns: str) -> tuple[Path, ...]:
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", *patterns],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    return tuple(sorted(ROOT / name for name in listed if (ROOT / name).exists()))


@cache
def python_files() -> tuple[Path, ...]:
    return _listed("*.py")


@cache
def ui_files() -> tuple[Path, ...]:
    return _listed(*(f"{UI.relative_to(ROOT)}/*{suffix}" for suffix in UI_SUFFIXES))


def _git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout


def _main_sources(path: str, suffixes: tuple[str, ...]) -> dict[str, str]:
    base = _git("merge-base", "origin/main", "HEAD").decode().strip()
    archive = tarfile.open(fileobj=io.BytesIO(_git("archive", base, path)))
    return {
        member.name: file.read().decode()
        for member in archive
        if member.name.endswith(suffixes) and member.isfile() and (file := archive.extractfile(member))
    }


@cache
def main_python_sources() -> dict[str, str]:
    return _main_sources(".", (".py",))


@cache
def main_ui_sources() -> dict[str, str]:
    return _main_sources(str(UI.relative_to(ROOT)), UI_SUFFIXES)


@cache
def top_packages() -> frozenset[str]:
    return frozenset(
        path.name
        for path in ROOT.iterdir()
        if path.is_dir() and (path / "__init__.py").exists() and path.name not in NOT_APP_CODE
    )


def module_name(path: Path) -> str:
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _package_of(path: Path) -> str:
    name = module_name(path)
    return name if path.name == "__init__.py" else name.rpartition(".")[0]


def is_app(path: Path) -> bool:
    return path.relative_to(ROOT).parts[0] in top_packages()


@cache
def _modules() -> frozenset[str]:
    return frozenset(module_name(path) for path in python_files())


@cache
def packages() -> frozenset[str]:
    return frozenset(module_name(path) for path in python_files() if path.name == "__init__.py" and is_app(path))


@cache
def tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def init_file(package: str) -> Path:
    return ROOT.joinpath(*package.split("."), "__init__.py")


@cache
def all_value(node: ast.stmt) -> ast.expr | None:
    if isinstance(node, ast.Assign) and any(
        isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
    ):
        return node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "__all__":
        return node.value
    return None


def public_names(package: str) -> frozenset[str] | None:
    for node in tree(init_file(package)).body:
        value = all_value(node)
        if value is not None:
            try:
                return frozenset(ast.literal_eval(value))
            except ValueError:
                return None
    return None


def where(path: Path, node: ast.AST) -> str:
    return f"{path.relative_to(ROOT)}:{node.lineno}"


def inside(module: str, package: str) -> bool:
    return package == "" or module == package or module.startswith(package + ".")


def resolve(path: Path, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    base = _package_of(path).split(".")
    base = base[: len(base) - node.level + 1]
    return ".".join(base + ([node.module] if node.module else []))


def _imports():
    for path in python_files():
        for node in ast.walk(tree(path)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield path, node, alias.name, None, alias.asname
            elif isinstance(node, ast.ImportFrom):
                module = resolve(path, node)
                for alias in node.names:
                    if f"{module}.{alias.name}" in _modules():
                        yield path, node, f"{module}.{alias.name}", None, alias.asname
                    else:
                        yield path, node, module, alias.name, alias.asname


def app_imports():
    for path, node, target, name, alias in _imports():
        if target.split(".")[0] in top_packages() and target in _modules():
            yield path, node, target, name, alias
