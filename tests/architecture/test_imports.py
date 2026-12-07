import ast
from collections import defaultdict

from tests.architecture.source_files import (
    app_imports,
    inside,
    is_app,
    module_name,
    packages,
    public_names,
    tree,
    where,
)


def test_imports_do_not_reach_inside_another_package():
    problems = set()
    for path, node, target, _name, _alias in app_imports():
        parent = target.rpartition(".")[0]
        if not inside(module_name(path), parent):
            problems.add(f"{where(path, node)}: {target}")
    assert sorted(problems) == [], (
        "A module imports its siblings directly and everything else from the `__init__.py` of the "
        "package that holds it. Export the name from that package's `__init__.py` `__all__` and import "
        "it from there:\n" + "\n".join(sorted(problems))
    )


def test_names_used_from_another_package_are_in_all():
    problems = set()
    for path, node, target, name, alias in app_imports():
        if target not in packages() or inside(module_name(path), target):
            continue
        public = public_names(target) or frozenset()
        if name == "*":
            problems.add(f"{where(path, node)}: from {target} import *")
        elif name is not None and name not in public:
            problems.add(f"{where(path, node)}: {target}.{name}")
        elif name is None and "." not in target:
            local = alias or target
            for use in ast.walk(tree(path)):
                if (
                    isinstance(use, ast.Attribute)
                    and isinstance(use.value, ast.Name)
                    and use.value.id == local
                    and use.attr not in public
                ):
                    problems.add(f"{where(path, use)}: {target}.{use.attr}")
    assert sorted(problems) == [], (
        "Code uses only names listed in a package's `__all__`. Add the name to `__all__` if it is "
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


def test_files_in_a_package_do_not_import_in_a_loop():
    edges: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for path, _node, target, _name, _alias in app_imports():
        source = module_name(path)
        if not is_app(path):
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
