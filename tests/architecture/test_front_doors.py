import ast
from collections import defaultdict
from functools import cache
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
NOT_APP_CODE = {"tests", "scripts"}
PATCH_CALLS = {"patch", "setattr", "delattr", "import_module", "__import__", "dict", "multiple", "object"}


@cache
def _python_files() -> tuple[Path, ...]:
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.py"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    return tuple(sorted(ROOT / name for name in listed if (ROOT / name).exists()))


@cache
def _top_packages() -> frozenset[str]:
    return frozenset(
        path.name
        for path in ROOT.iterdir()
        if path.is_dir() and (path / "__init__.py").exists() and path.name not in NOT_APP_CODE
    )


def _module_name(path: Path) -> str:
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _package_of(path: Path) -> str:
    name = _module_name(path)
    return name if path.name == "__init__.py" else name.rpartition(".")[0]


def _is_app(path: Path) -> bool:
    return path.relative_to(ROOT).parts[0] in _top_packages()


@cache
def _modules() -> frozenset[str]:
    return frozenset(_module_name(path) for path in _python_files())


@cache
def _packages() -> frozenset[str]:
    return frozenset(_module_name(path) for path in _python_files() if path.name == "__init__.py" and _is_app(path))


@cache
def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(), filename=str(path))


def _init(package: str) -> Path:
    return ROOT.joinpath(*package.split("."), "__init__.py")


@cache
def _public_names(package: str) -> frozenset[str] | None:
    for node in _tree(_init(package)).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ):
            try:
                return frozenset(ast.literal_eval(node.value))
            except ValueError:
                return None
    return None


def _where(path: Path, node: ast.AST) -> str:
    return f"{path.relative_to(ROOT)}:{node.lineno}"


def _inside(module: str, package: str) -> bool:
    return package == "" or module == package or module.startswith(package + ".")


def _resolve(path: Path, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    base = _package_of(path).split(".")
    base = base[: len(base) - node.level + 1]
    return ".".join(base + ([node.module] if node.module else []))


def _imports():
    for path in _python_files():
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield path, node, alias.name, None, alias.asname
            elif isinstance(node, ast.ImportFrom):
                module = _resolve(path, node)
                for alias in node.names:
                    if f"{module}.{alias.name}" in _modules():
                        yield path, node, f"{module}.{alias.name}", None, alias.asname
                    else:
                        yield path, node, module, alias.name, alias.asname


def _app_imports():
    for path, node, target, name, alias in _imports():
        if target.split(".")[0] in _top_packages() and target in _modules():
            yield path, node, target, name, alias


def test_every_package_declares_its_public_names():
    problems = [f"{_init(package).relative_to(ROOT)}" for package in sorted(_packages()) if _public_names(package) is None]
    assert problems == [], (
        "Every package and sub-package lists its public names in a literal `__all__` in `__init__.py`. "
        "Add one to:\n" + "\n".join(problems)
    )


def test_front_doors_hold_only_imports_and_public_names():
    problems = []
    for package in sorted(_packages()):
        for index, node in enumerate(_tree(_init(package)).body):
            docstring = index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            public_names = isinstance(node, ast.Assign) and [
                target.id for target in node.targets if isinstance(target, ast.Name)
            ] == ["__all__"]
            if not (docstring or public_names or isinstance(node, (ast.Import, ast.ImportFrom))):
                problems.append(_where(_init(package), node))
    assert problems == [], (
        "An `__init__.py` holds only imports and `__all__`. Move this code into a private module "
        "and import it from there:\n" + "\n".join(problems)
    )


def test_package_contents_are_private():
    problems = set()
    for path in _python_files():
        if not _is_app(path) or not (path.parent / "__init__.py").exists():
            continue
        parts = path.relative_to(ROOT).parts
        for index, part in enumerate(parts[1:], start=1):
            if part.startswith("_"):
                continue
            problems.add("/".join(parts[: index + 1]) + ("/" if index < len(parts) - 1 else ""))
            break
    assert sorted(problems) == [], (
        "Everything inside a package except `__init__.py` and `__main__.py` is private, so its name "
        "starts with `_`. Rename these and export what callers need from the package's `__init__.py`:\n"
        + "\n".join(sorted(problems))
    )


def test_imports_go_through_front_doors():
    problems = set()
    for path, node, target, _name, _alias in _app_imports():
        parent = target.rpartition(".")[0]
        if not _inside(_module_name(path), parent):
            problems.add(f"{_where(path, node)}: {target}")
    assert sorted(problems) == [], (
        "A module imports its siblings directly and everything else through the front door of the "
        "package that holds it. Export the name from that package's `__init__.py` `__all__` and import "
        "it from there:\n" + "\n".join(sorted(problems))
    )


def test_imported_names_are_public():
    problems = set()
    for path, node, target, name, alias in _app_imports():
        if target not in _packages() or _inside(_module_name(path), target):
            continue
        public = _public_names(target) or frozenset()
        if name == "*":
            problems.add(f"{_where(path, node)}: from {target} import *")
        elif name is not None and name not in public:
            problems.add(f"{_where(path, node)}: {target}.{name}")
        elif name is None and "." not in target:
            local = alias or target
            for use in ast.walk(_tree(path)):
                if (
                    isinstance(use, ast.Attribute)
                    and isinstance(use.value, ast.Name)
                    and use.value.id == local
                    and use.attr not in public
                ):
                    problems.add(f"{_where(path, use)}: {target}.{use.attr}")
    assert sorted(problems) == [], (
        "Code uses only names listed in a front door's `__all__`. Add the name to `__all__` if it is "
        "part of the package's API, or stop using it:\n" + "\n".join(sorted(problems))
    )


def _child(module: str, package: str) -> str:
    rest = module[len(package) + 1 :] if package else module
    return rest.split(".")[0]


def _common_package(left: str, right: str) -> str:
    shared = []
    for a, b in zip(left.split(".")[:-1], right.split(".")[:-1]):
        if a != b:
            break
        shared.append(a)
    return ".".join(shared)


def _find_cycle(edges: dict[str, set[str]]) -> list[str] | None:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(edges.get(node, ())):
            if state.get(nxt) == 1:
                return stack[stack.index(nxt) :] + [nxt]
            if nxt not in state and (found := visit(nxt)):
                return found
        stack.pop()
        state[node] = 2
        return None

    for node in sorted(edges):
        if node not in state and (found := visit(node)):
            return found
    return None


def test_siblings_do_not_import_each_other_in_a_loop():
    edges: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for path, _node, target, _name, _alias in _app_imports():
        source = _module_name(path)
        if not _is_app(path):
            continue
        package = _common_package(source + ".x", target + ".x")
        if package == "" or source == package or target == package:
            continue
        left, right = _child(source, package), _child(target, package)
        if left != right:
            edges[package][left].add(right)
    problems = []
    for package in sorted(edges):
        cycle = _find_cycle(edges[package])
        if cycle:
            problems.append(f"{package}: " + " -> ".join(cycle))
    assert problems == [], (
        "Modules and sub-packages in the same package must not import each other in a loop. Move the "
        "shared code into its own sibling that both import:\n" + "\n".join(problems)
    )


def _call_name(node: ast.Call) -> str:
    func = node.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""


def _private_path(text: str) -> bool:
    parts = text.split(".")
    return parts[0] in _top_packages() and any(part.startswith("_") and not part.startswith("__") for part in parts[1:])


def _private_attribute(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith("_")
        and not node.value.startswith("__")
    )


def test_tests_do_not_patch_private_code():
    problems = []
    for path in _python_files():
        if path.relative_to(ROOT).parts[0] != "tests":
            continue
        for node in ast.walk(_tree(path)):
            if not isinstance(node, ast.Call) or _call_name(node) not in PATCH_CALLS:
                continue
            strings = [arg.value for arg in node.args[:2] if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
            if any(_private_path(text) for text in strings) or (len(node.args) > 1 and _private_attribute(node.args[1])):
                problems.append(_where(path, node))
    assert problems == [], (
        "Tests never patch private code. Make the code take the dependency as an argument "
        "that defaults to the real one, and pass a fake from the test:\n" + "\n".join(problems)
    )
